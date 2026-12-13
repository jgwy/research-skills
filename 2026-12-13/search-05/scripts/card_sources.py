"""Use a paper's original short evidence keys without losing its version and printed page."""
from collections import defaultdict
import re
from evidence_lines import clean, occurrences

TAG=re.compile(r'^\s*(?:[-*]\s+)?\[([^\]\n]{1,120})\]\s+(.+)$')
PAGE=re.compile(r'(?<!\w)(?:p{1,2}\.?|pages?)\s*(\d+)(?:\s*[-–]\s*(\d+))?',re.I)
HEAD=re.compile(r'^#+\s+([\w.\-:]+)(?:\s*[·|:–—]|\s+[–-]\s+|\s*$)')
KEYS=('anchor','source_key','paragraph_key','card_id')
MANY=('anchors','evidence_keys','source_keys','paragraph_keys')


def field(row,choices):
    for k in choices:
        x=row.get(k)
        if isinstance(x,(int,str)) and str(x).strip():return str(x).strip()
    return ''


def string_keys(row):
    for field_name in MANY:
        raw=row.get(field_name)
        if isinstance(raw,str):raw=[raw]
        if not isinstance(raw,list):continue
        for src in raw:
            if isinstance(src,str) and src.strip():yield src.strip()


def index(folder,case):
    from source_scan import inside, study_sources
    ids=defaultdict(set)
    for label,paths in study_sources(case).items():
        for p in paths:ids[inside(folder,p)].add(str(label))
    refs=defaultdict(list)
    for p in sorted(folder.rglob('*')):
        if p.is_symlink() or p.suffix.lower() not in ('.md','.txt','.text') or p.name in ('task.md','README.md') or not p.is_file() or p.stat().st_size>3_000_000:continue
        rows=p.read_text(encoding='utf-8-sig',errors='replace').splitlines()
        names=ids[p.resolve()]
        if not names:
            header=next((HEAD.match(s) for s in rows[:4] if HEAD.match(s)),None)
            if header:names={header[1]}
        file=str(p.relative_to(folder))
        for i,line in enumerate(rows):
            m=TAG.match(line)
            if not m:continue
            key=m[1].strip()
            j=i+1
            while j<len(rows) and rows[j].strip() and not TAG.match(rows[j]) and not rows[j].startswith('#'):j+=1
            text=clean(' '.join([m[2],*rows[i+1:j]]))
            pages=set()
            for match in PAGE.finditer(text):
                a,b=int(match[1]),int(match[2] or match[1])
                if 0<=b-a<30:pages.update(range(a,b+1))
            refs[key].append(dict(file=file,line=f'L{i+1}'+(f'-L{j}' if j>i+1 else ''),pages=sorted(pages),ids=sorted(names),text=text,key=key))
    return refs


def resolve(index,key,study='',page=None,quote='',file=''):
    label=str(key).strip().strip('[]')
    matches=index.get(label,[])
    study=str(study or '').strip().casefold()
    problem=''
    if file:
        by_file=[x for x in matches if x['file']==file]
        if by_file:matches=by_file
        elif matches:problem='key does not occur in the named file'
    if study:
        scoped=[x for x in matches if study in {s.casefold() for s in x['ids']}]
        if scoped:matches=scoped
        elif matches and all(x['ids'] for x in matches):problem='key belongs to another paper'
    if page is not None and str(page).strip():
        p=re.fullmatch(r'(?:[pP](?:age)?\.?\s*)?(\d+)',str(page).strip())
        if p:
            subset=[x for x in matches if int(p[1]) in x['pages']]
            if subset:matches=subset
            elif matches:problem=problem or 'printed page differs or is not stated'
        else:problem=problem or 'check the printed page format'
    if len(matches)!=1:
        return dict(file=file,locator='['+label+']',quote=quote,hit='',left='',right='',
                    finding='ambiguous paper and paragraph' if matches else 'paragraph key unavailable',attention='')
    row=matches[0]
    table=row['text']
    left,hit,right,attention=table,'','',''
    if quote:
        found=occurrences(table,quote)
        literal=clean(quote)
        if not found and literal:
            alternate=literal[0].swapcase()+literal[1:]
            if alternate!=literal:
                found=occurrences(table,alternate)
                if found:attention='initial capital differs, compare with the original'
        if not found:problem=problem or 'quote missing at paragraph'
        else:
            a,b,edge=next(((a,b,w) for a,b,w in found if not w),found[0])
            problem=problem or edge
            left,hit,right=table[:a],table[a:b],table[b:]
            fragments=re.findall(r'["“]([^"”]+)["”]',table)
            if fragments and not any(table[a:b] in fragment for fragment in fragments):
                attention='passage is outside the marked verbatim excerpts'
            if len(found)>1:attention='repeated phrase in this paragraph'
    return dict(file=row['file'],locator='['+label+'] '+row['line'],quote=quote,left=left,hit=hit,right=right,
                finding=problem or 'verified',attention=attention)


def reference_map(directory,case,result):
    """Track scientific section labels and line references separately from printed page numbers."""
    cards=index(directory,case)
    by_path=defaultdict(list)
    if not cards:return by_path
    def visit(obj,path='$',paper=''):
        if isinstance(obj,list):
            for i,part in enumerate(obj):visit(part,f'{path}[{i}]',paper)
        if not isinstance(obj,dict):return
        paper=field(obj,('paper','study','study_id','article_id')) or paper
        key=field(obj,KEYS)
        if key and ('quote' in obj or 'page' in obj):
            by_path[path].append(resolve(cards,key,paper,obj.get('page'),field(obj,('quote','verbatim','excerpt')),field(obj,('file','source_file'))))
            if 'locator' in obj and 'file' in obj and obj.get('quote'):
                from evidence_lines import quote_match
                status=quote_match(directory,obj['file'],obj['locator'],obj['quote'],{})
                if status!='verified':by_path[path][-1]['attention']='secondary text location: '+status
        for value in string_keys(obj):
            by_path[path].append(resolve(cards,value,paper))
        for k,v in obj.items():
            if isinstance(v,(list,dict)):visit(v,f'{path}.{k}',paper)
    visit(result)
    return by_path


def summarize(cards):
    spots=[(where,a) for where,rows in cards.items() for a in rows]
    problems=[(path,a['file'],a['locator'],a['finding'],a['attention']) for path,a in spots if a['finding']!='verified' or a['attention']]
    return dict(references=len(spots),located=sum(a['finding']=='verified' for _,a in spots),
                exact_quotes=sum(bool(a['quote']) and a['finding']=='verified' and not a['attention'] for _,a in spots),
                quoted=sum(bool(a['quote']) for _,a in spots),review=problems)
