"""Join a source citation to its actual delivered page, tracking distinct publication folios."""
import json
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from evidence_lines import physical_page, occurrences, clean, excerpt
from source_scan import inside
from card_sources import field

PAGES=('packet_page','physical_page','printed_page')
ALIASES={'packet':'packet_page','excerpt':'packet_page','local':'packet_page',
         'physical':'physical_page','original':'physical_page','source':'physical_page',
         'printed':'printed_page','journal':'printed_page','folio':'printed_page'}
TAG=re.compile(r'\b('+'|'.join(ALIASES)+r')\s*(?:(?:pdf|article)\s*)?(?:(?:p(?:age)?\.?|no\.?)\s*)?[:#=,]?\s*(\d+)',re.I)
NUMBER=re.compile(r'(?:^|[\s,;(])(?:p(?:age)?\.?\s*|#)(\d+)\b',re.I)


def resolve_pages(locator,original_map):
    """Intersect any explicitly supplied coordinates. Do not search the entire paper for an easier match."""
    address=clean(str(locator))
    coords=[(ALIASES[m[1].lower()],int(m[2])) for m in TAG.finditer(address)]
    bare=None
    if not coords:
        hit=NUMBER.search(address)
        if hit:bare=int(hit[1])
        elif address.isnumeric():bare=int(address)
        else:return [],'unrecognized page notation'
    if not original_map:
        if coords and any(k=='printed_page' for k,v in coords):return [],'printed page requires the supplied page map'
        numbers={bare} if bare else set(v for k,v in coords)
        if len(numbers)==1:return [(numbers.pop(),{})],''
        return [],'inconsistent or unmapped coordinates'
    candidates=[]
    for row in original_map:
        if not isinstance(row,dict) or 'packet_page' not in row:continue
        nums={k:int(row[k]) for k in PAGES if str(row.get(k,'')).isnumeric()}
        if (coords and all(nums.get(k)==v for k,v in coords)) or (bare is not None and bare in nums.values()):
            candidates.append((int(row['packet_page']),nums))
    return (candidates,'') if candidates else ([], 'page missing from this edition or incompatible page coordinates')


def forms(text):
    # Retain signs, exponents, case and punctuation. A ligature or a word split over lines
    # can be recovered without treating unrelated numbers or words as an equivalent quote.
    text=unicodedata.normalize('NFC',text).translate(str.maketrans({'ﬁ':'fi','ﬂ':'fl','ﬀ':'ff','ﬃ':'ffi','ﬄ':'ffl','\u00ad':''}))
    yield clean(text)
    for replacement in ('-', ''):
        joined=re.sub(r'(?<=[A-Za-z])-\s*\n\s*(?=[a-z])',replacement,text)
        if joined!=text:yield clean(joined)


def page_views(file,n,cache):
    key=(file,'views',n)
    if key in cache:return cache[key]
    if not 0<n<=20000:return []
    texts=['\n'.join(physical_page(file,n,cache))]
    if shutil.which('pdftotext'):
        for option in ([],['-raw']):
            try:
                run=subprocess.run(['pdftotext','-f',str(n),'-l',str(n),*option,'-enc','UTF-8',str(file),'-'],
                    check=True,capture_output=True,timeout=10)
                texts.append(run.stdout.decode('utf-8','replace'))
            except (OSError,subprocess.SubprocessError):continue
    cache[key]=list(dict.fromkeys(v for text in texts for v in forms(text) if v))
    return cache[key]


def failed(file,loc,quote,reason):
    return dict(file=file,locator=loc,quote=quote,left='',hit='',right='',attention='',finding=reason)


def pdf_match(root,source,loc,quote,cache):
    name=source['file']
    file=inside(root,name)
    if not file or not file.is_file():return failed(name,loc,quote,'source unavailable')
    possibilities,error=resolve_pages(loc,source.get('pages'))
    hits=[]
    readable=False
    for page,coords in possibilities:
        found=False
        for text in page_views(file,page,cache):
            readable=True
            for candidate in forms(quote):
                spans=occurrences(text,candidate)
                matches=[(a,b) for a,b,w in spans if not w]
                if not matches:continue
                a,b=matches[0]
                zones=' · '.join(f"{key.split('_')[0]} {coords[key]}" for key in PAGES if key in coords)
                where=zones or 'packet '+str(page)
                attention='same phrase repeated on this page' if len(matches)>1 else ''
                opening=re.match(r'[A-Za-z]{2,}\s+[A-Za-z]{2,}',candidate)
                if opening:
                    join=r'\b[A-Za-z]{1,20}-\s+'+re.escape(opening[0])+r'\b'
                    if any(re.search(join,other) for other in page_views(file,page,cache)):
                        attention='possible initial word fragment at a line break, inspect the full word'
                if a and text[a-1].isalpha() and text[a].isalpha() and text[a].isascii():
                    attention='quotation starts inside a word'
                hits.append(dict(file=name,locator=str(loc),actual_page=page,coordinates=coords,
                    quote=quote,hit=text[a:b],left=text[max(0,a-88):a],right=text[b:b+94],
                    finding='verified',attention=attention,resolved=where))
                found=True
                break
            if found:break
    if len(hits)==1:return hits[0]
    if len(hits)>1:return failed(name,loc,quote,'ambiguous page basis, provide packet, printed or physical label')
    row=failed(name,loc,quote,error or ('quote missing at the cited page' if readable else 'no extractable text on cited page'))
    # A unique alternative page is a lead for a reader. It never validates the supplied locator.
    pages=source.get('pages',[])
    if len(pages)<=60 and len(clean(quote))>=10:
        previous=set(v for v,_ in possibilities)
        alternatives=[]
        for coords in pages:
            if not isinstance(coords,dict) or not str(coords.get('packet_page','')).isdigit():continue
            page=int(coords['packet_page'])
            if page in previous:continue
            if any(any(not reason for _,_,reason in occurrences(view,probe)) for view in page_views(file,page,cache) for probe in forms(quote)):
                alternatives.append(coords)
        if len(alternatives)==1:
            hint=' · '.join(f"{k.split('_')[0]} {alternatives[0][k]}" for k in PAGES if k in alternatives[0])
            row.update(attention='check the matching passage on '+hint,suggested_locator=alternatives[0])
        elif alternatives:row['attention']='several other pages contain the phrase, inspect the intended context'
    return row


def record_match(root,source,locator,quote,cache):
    name=source['file']
    path=inside(root,name)
    if not path or not path.is_file():return failed(name,locator,quote,'missing document')
    if path.suffix.lower()=='.pdf':return pdf_match(root,source,locator,quote,cache)
    l=locator
    if path.suffix.lower() in ('.txt','.md') and not re.fullmatch(r'L\d+(?:[-–]L?\d+)?',l,re.I):
        if path not in cache:
            from source_scan import source_rows
            cache[path]=dict(source_rows(path))
        candidates=[]
        for line,text in cache[path].items():
            tag=re.match(r'^\s*(?:\[([^\]]+)\]|([\w.\-]+)\s*(?:[—–:|]|\s-\s))',text)
            if not tag:continue
            key=tag[1] or tag[2]
            if re.search(r'(?<![\w-])'+re.escape(key)+r'(?![\w-])',l):candidates.append(line)
        if len(candidates)!=1:return failed(name,locator,quote,'record missing or ambiguous')
        l=candidates[0]
    result=excerpt(root,name,l,quote,cache)
    return dict(result,file=name,quote=quote,locator=locator,resolved=l,
                finding='verified' if result['hit'] and result.get('attention','') in ('','repeated phrase, check the intended occurrence','nearby negation, read the complete sentence') else result['attention'] or 'unresolved')


def bind(root,case,values,custom=None):
    """Explicit source map wins. A stem can associate one source only when unambiguous."""
    files=[f.relative_to(root).as_posix() for f in root.rglob('*') if f.is_file() and not f.is_symlink()
           and f.suffix.lower() in ('.txt','.md','.pdf') and f.name not in ('task.md','README.md')]
    source_map={}
    for k,v in (custom or {}).items():
        source_map[str(k).casefold()]={'file':v} if isinstance(v,str) else dict(v)
    for item in case.get('study_inventory',[]):
        if not isinstance(item,dict):continue
        label=field(item,('source_id','study','id','paper_id'))
        if label and item.get('file'):source_map.setdefault(label.casefold(),{'file':item['file']})
    maps={}
    for name in ('page-map.json','page_map.json','pages.json'):
        p=root/name
        if p.is_file() and not p.is_symlink() and p.stat().st_size<2_000_000:
            parsed=json.loads(p.read_text(encoding='utf-8-sig'))
            if isinstance(parsed,dict):maps.update({str(k).casefold():v for k,v in parsed.items() if isinstance(v,list)})
    cache={}
    def match(label,file,loc,quote):
        label=label.casefold()
        spec=dict(source_map.get(label,{}))
        if not spec and label:
            possible=[f for f in files if Path(f).stem.casefold()==label]
            if not possible:
                possible=[f for f in files if re.match(re.escape(label)+r'[-_ .]+(?:pages?|excerpt|packet|paper|full[-_ ]?text)\b',Path(f).stem.casefold())]
            if len(possible)==1:spec={'file':possible[0]}
        if file and 'file' in spec and spec['file']!=file:
            if inside(root,spec['file'])!=inside(root,file):return failed(file,loc,quote,'file differs from cited study')
        if not spec and file:spec={'file':file}
        if not spec:return failed('',loc,quote,'source ID is not uniquely mapped to a document')
        if label in maps:spec.setdefault('pages',maps[label])
        if 'pages' not in spec and file:
            stem=Path(spec['file']).stem.casefold()
            possible_maps=[k for k in maps if stem==k or re.fullmatch(re.escape(k)+r'[-_ .]+(?:pages?|excerpt|packet|paper|full[-_ ]?text)',stem)]
            if len(possible_maps)==1:spec['pages']=maps[possible_maps[0]]
        return record_match(root,spec,loc,quote,cache)
    return match


def edition_matches(directory,case,result,keys,custom=None):
    match=bind(directory,case,result,custom)
    def visit(node,where='$',label=''):
        if isinstance(node,list):
            for i,value in enumerate(node):visit(value,f'{where}[{i}]',label)
        if not isinstance(node,dict):return
        label=field(node,('source_id','study_id','study','paper','paper_id','article_id','document_id','doc')) or label
        quote=field(node,('quote',))
        loc=field(node,('locator','page','position','page_number','source_locator'))
        filename=field(node,('file','source_file','filename'))
        coords=[f"{key.split('_')[0]} {node[key]}" for key in PAGES if str(node.get(key,'')).isdigit()]
        if coords:
            raw=loc
            if len(coords)==1 and raw and (NUMBER.fullmatch(raw) or raw.isnumeric()) and coords[0].startswith('printed'):
                raw_value=raw if raw.isnumeric() else NUMBER.fullmatch(raw)[1]
                if int(raw_value)==int(coords[0].split()[-1]):raw=''
                else:raw='packet '+raw
            loc=' · '.join(([raw] if raw else [])+coords)
        label_loc=field(node,('record_label','packet_label','paragraph_id','section_id'))
        if quote and label_loc and (filename or label):
            check=match(label,filename,label_loc,quote)
            if loc and loc!=label_loc:
                previous=match(label,filename,loc,quote)
                if previous['finding']!='verified':check['attention']='check secondary line location '+loc
            if check['finding']=='verified':check['resolved']=label_loc+' · '+str(check.get('resolved',loc))
            keys[where].append(check)
        if quote and loc and (filename or label):
            if where not in keys and (not filename or filename.lower().endswith('.pdf') or not re.fullmatch(r'L\d+(?:[-–]L?\d+)?|\$.*',loc)):
                keys[where].append(match(label,filename,loc,quote))
        for k,v in node.items():
            if isinstance(v,(list,dict)):visit(v,f'{where}.{k}',label)
    visit(result)
    return keys
