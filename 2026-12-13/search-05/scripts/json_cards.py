"""Bind a supplied passage key to its original JSON record, text and source location."""
import json
import re
from collections import defaultdict
from pathlib import Path
from evidence_lines import clean, occurrences


COLLECTIONS = {'evidence', 'passages', 'excerpts', 'paragraphs', 'fragments', 'anchors', 'snippets'}
KEYS = ('evidence_id', 'passage_id', 'paragraph_id', 'fragment_id', 'paragraph_key', 'anchor', 'source_key', 'card_id', 'key', 'id')
TEXT = ('text', 'passage', 'excerpt', 'quotation', 'verbatim', 'content', 'quote', 'body')
PAPERS = ('study', 'study_id', 'paper', 'paper_id', 'document_id', 'article_id')
POSITIONS = ('locator', 'location', 'source_locator', 'section', 'position')
PAGES = ('page', 'page_number', 'printed_page', 'pdf_page')


def scalar(record, names):
    for name in names:
        value = record.get(name)
        if isinstance(value, (str, int)) and str(value).strip():
            return str(value).strip()
    return ''


def child_path(path, key):
    if isinstance(key, int):
        return f'{path}[{key}]'
    if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9-]*', key):
        return path + '.' + key
    return path + '[' + json.dumps(key, ensure_ascii=False) + ']'


def index(root, case):
    from source_scan import study_sources
    allowed = study_sources(case)
    entries = defaultdict(list)
    for file in sorted(root.rglob('*.json')):
        if file.is_symlink() or file.name=='case.json' or file.stat().st_size>5_000_000:
            continue
        try: data = json.loads(file.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError): continue
        name=file.relative_to(root).as_posix()
        papers={k for k, files in allowed.items() if name in files}
        def add(key, body, text_path, record_path, source, page='', locator=''):
            if key and isinstance(body,str) and body.strip():
                entries[str(key)].append(dict(file=name, text=clean(body), path=text_path,
                    record=record_path, study=source, page=page, locator=locator))
        def walk(node, path, study, collection=False, map_key=''):
            if isinstance(node,list):
                for i, item in enumerate(node):
                    walk(item,child_path(path,i),study,collection)
                return
            if not isinstance(node,dict):
                if collection and map_key:add(map_key,node,path,path,study)
                return
            explicit=scalar(node,PAPERS)
            if not explicit and any(k in node for k in COLLECTIONS):
                explicit=scalar(node,('source','id'))
            scope={explicit} if explicit else study
            key=scalar(node,KEYS) or map_key
            text_name=next((k for k in TEXT if isinstance(node.get(k),str) and node[k].strip()),None)
            page=scalar(node,PAGES)
            loc=scalar(node,POSITIONS)
            if key and text_name and (collection or page or loc):
                add(key,node[text_name],child_path(path,text_name),path,scope,page,loc)
                return
            for k, item in node.items():
                if k in COLLECTIONS or isinstance(item,(dict,list)) or (collection and not text_name):
                    walk(item,child_path(path,k),scope,k in COLLECTIONS or collection,k if collection else '')
        walk(data,'$',papers or {file.stem})
    return entries


def verify(entries, key, study, filename, page, loc, quote):
    candidates=entries.get(key,[])
    label='['+key+']'
    def failed(reason):
        return dict(file=filename,locator=label,quote=quote,hit='',left='',right='',attention='',finding=reason)
    if not candidates:return failed('unknown source passage ID')
    if filename:
        candidates=[r for r in candidates if Path(r['file'])==Path(filename)]
        if not candidates:return failed('passage ID belongs to another file')
    if study:
        candidates=[r for r in candidates if study.casefold() in {s.casefold() for s in r['study']}]
        if not candidates:return failed('passage ID belongs to another study')
    if page:
        page_no=lambda s:re.sub(r'(?i)^\s*(?:(?:printed|pdf)\s+)?p(?:age)?\.?\s*','',s).strip()
        candidates=[r for r in candidates if page_no(r['page'])==page_no(page)]
        if not candidates:return failed('page disagrees with the keyed source record')
    if loc:
        if loc.startswith('$'):
            candidates=[r for r in candidates if loc in (r['path'],r['record'])]
        else:
            def position_matches(row):
                if loc==key or clean(loc).casefold()==clean(row['locator']).casefold():return True
                match=re.fullmatch(r'(?:pdf\s+|printed\s+)?p(?:age)?\.?\s*(\d+)',loc,re.I)
                return bool(match and match[1]==row['page'])
            candidates=[r for r in candidates if position_matches(r)]
        if not candidates:return failed('locator and passage ID identify different records')
    if len(candidates)!=1:return failed('ambiguous passage ID; supply study, file or record location')
    row=candidates[0]; text=row['text']
    result=dict(file=row['file'],locator=label,resolved=f"{label} {row['path']}",quote=quote,hit='',left=text,right='',attention='',finding='verified')
    if quote:
        hits=occurrences(text,quote)
        if not hits:result['finding']='quotation absent from this keyed record'
        else:
            a,b,warning=next((h for h in hits if not h[2]),hits[0])
            result.update(left=text[:a],hit=text[a:b],right=text[b:],finding=warning or 'verified')
    return result


def attach(root,case,result,cards):
    entries=index(root,case)
    if not entries:return
    def walk(node,where='$',paper='',parent=''):
        if isinstance(node,list):
            for i,x in enumerate(node):walk(x,child_path(where,i),paper,parent)
            return
        if not isinstance(node,dict):return
        paper=scalar(node,PAPERS) or paper
        key=scalar(node,KEYS[:-2])
        quote=scalar(node,('quote','verbatim','excerpt','quotation'))
        if not key and quote and parent in COLLECTIONS|{'citations','evidence_quotes','locations','supports'}:
            key=scalar(node,('key','id'))
        filename=scalar(node,('file','source_file','filename'))
        page=scalar(node,PAGES);loc=scalar(node,POSITIONS)
        if key and (quote or loc or page) and (key in entries or where not in cards):
            cards[where].append(verify(entries,key,paper,filename,page,loc,quote))
        many=next((node[k] for k in ('evidence_ids','passage_ids','fragment_ids','paragraph_ids') if isinstance(node.get(k),(list,str))),[])
        if isinstance(many,str):many=re.split('[,;|]',many)
        for value in many:
            if isinstance(value,str) and value.strip():
                cards[where].append(verify(entries,value.strip(),paper,'','','',''))
        for k,value in node.items():
            if isinstance(value,(dict,list)):walk(value,child_path(where,k),paper,k)
    walk(result)
