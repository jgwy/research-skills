"""Tie native reading marks and dated reading events back to independently reopenable sources."""
from collections import defaultdict
from pathlib import Path
import json
from html.parser import HTMLParser


def pdf_mark(page, annot, cache):
    """Keep native identity and per-quad physical evidence, including nearby line context."""
    meta=annot.info or {}
    data={'pdf_subject':meta.get('subject') or '', 'pdf_nm':meta.get('id') or '',
          'pdf_xref':annot.xref,'page_rotation':page.rotation,
          'coordinate_space':'unrotated PDF page, top-left origin, points',
          'page_cropbox':list(page.cropbox)}
    vertices=annot.vertices or []
    if annot.type[0] not in (8,9,10,11) or not vertices:return data
    if 'lines' not in cache:
        lines=[]
        for b in page.get_text('dict')['blocks']:
            for line in b.get('lines',[]):
                text=''.join(sp['text'] for sp in line['spans']).strip()
                if text:lines.append((line['bbox'],text))
        cache['lines']=lines
    quads=[];neighbors=[]
    for i in range(0,len(vertices)-3,4):
        quad=[(round(float(x),3),round(float(y),3)) for x,y in vertices[i:i+4]]
        quads.append(quad)
        x0=min(x for x,y in quad);x1=max(x for x,y in quad)
        y0=min(y for x,y in quad);y1=max(y for x,y in quad)
        for direction in ('above','below'):
            options=[]
            for bbox,text in cache['lines']:
                l,t,r,b=bbox
                overlap=min(r,x1)-max(l,x0)
                if overlap<min((x1-x0)*.35,(r-l)*.7):continue
                gap=(y0-b) if direction=='above' else (t-y1)
                if -.2<=gap<=max(32.,3*(y1-y0)):
                    options.append((gap,bbox,text))
            if options:
                _,bbox,text=min(options,key=lambda x:x[0])
                row={'direction':direction,'text':text[:320],'bbox':[round(v,2) for v in bbox]}
                if row not in neighbors:neighbors.append(row)
    return {**data,'quad_points':quads,'nearby_lines':neighbors[:6]}


def accessible(record):
    return record.get('readable',True) is not False and record.get('role') not in ('withheld','restricted','access_restricted')


def records(value):
    if isinstance(value,list):return value
    return []


class ElementText(HTMLParser):
    def __init__(self, ident):
        super().__init__(convert_charrefs=True)
        self.ident=ident;self.stack=[];self.matches=[]
    def handle_starttag(self, tag, attrs):
        target=self.stack[-1][1] if self.stack else None
        if dict(attrs).get("id")==self.ident:
            self.matches.append([]);target=self.matches[-1]
        if tag not in ("br","hr","img","meta","link","input","source","area","base","col","embed","param","track","wbr"):
            self.stack.append((tag,target))
    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                self.stack=self.stack[:i];break
    def handle_data(self, text):
        if self.stack and self.stack[-1][1] is not None:self.stack[-1][1].append(text)


def check_clip(root,row):
    selector=row.get("selector");quote=row.get("quote")
    if not isinstance(selector,str) or not selector.startswith("#") or not isinstance(quote,str):return
    path=(root/row["source_path"]).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in (".htm",".html") or not path.is_file():return
    parser=ElementText(selector[1:])
    parser.feed(path.read_text(encoding="utf-8",errors="replace"))
    surface=" ".join(" ".join(parser.matches[0]).split()) if len(parser.matches)==1 else ""
    snippet=" ".join(quote.split())
    if snippet and snippet in surface:
        row["anchor_status"]="verified_dom_quote";row["anchor_text"]=surface[:650]
    else:
        row["anchor_status"]="needs_anchor_review"
        row["recovery"]="Recover a unique DOM id and selected quote from the original HTML edition."


def build_events(inv,manifest):
    sources={m['file_id']:m for m in manifest if m.get('file_id') and accessible(m)}
    inventory={f['id']:f for f in inv['files'] if f.get('id') and accessible(f)}
    root=Path(inv['input_root']).resolve()
    by_path={m['source_path']:m for m in sources.values() if m.get('source_path')}
    by_name=defaultdict(list)
    for path,m in by_path.items():by_name[Path(path).name].append(m)
    rows=[]
    for fid,source in inventory.items():
        if fid not in sources or Path(source['rel']).suffix.casefold()!='.json':continue
        path=(root/source['rel']).resolve()
        if not path.is_relative_to(root) or not path.is_file():continue
        try:document=json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError):continue
        if not isinstance(document,dict):continue
        sequence=next(((key,v) for key,v in document.items() if key.casefold() in ('events','reading_events','reading_history','history') and isinstance(v,list)),None)
        if not sequence:continue
        key,events=sequence
        for j,e in enumerate(events):
            if not isinstance(e,dict):continue
            action=e.get('action') or e.get('event_type') or e.get('type')
            if not action:continue
            raw=e.get('file') or e.get('source_path') or e.get('path') or e.get('file_id')
            if raw is not None and not isinstance(raw,str):continue
            direct=by_path.get(raw) or sources.get(raw)
            if raw and not direct:
                # Relative-to-export location is explicit. Use a basename only if unambiguous.
                direct=by_path.get(str(Path(source['rel']).parent/raw))
                if not direct and len(Path(raw).parts)==1 and len(by_name[raw])==1:direct=by_name[raw][0]
            source_id=e.get('id') or e.get('event_id')
            row={'event_id':source_id,'source_record':f"{source['rel']}#/{key}/{j}",'action':action,
                 'timestamp':e.get('at') or e.get('timestamp') or e.get('date'),'original_file':raw}
            for field in ('selector','clip_id','external_id','annotation_id','quote','note','text','page'):
                if e.get(field) is not None:row[field]=e[field]
            if direct and direct['file_id'] in inventory:
                role=direct.get('role','');row.update(file_id=direct['file_id'],source_path=direct['source_path'],
                    file_sha256=direct.get('sha256'),edition=direct.get('version_label'),file_role=role,disposition='recorded_on_source')
                successor=sources.get(direct.get('superseded_by'))
                if role in ('duplicate','duplicate_copy','alias') and successor and                         direct.get('sha256') and direct['sha256']==successor.get('sha256'):
                    row.update(disposition='exact_copy_access',canonical_file_id=successor['file_id'],canonical_path=successor['source_path'])
                elif role=='superseded':
                    row.update(disposition='historical_edition',successor_file_id=direct.get('superseded_by'))
            else:
                row.update(disposition='needs_source_review',recovery='Recover the source and edition plus a quote and page/position or DOM anchor.')
                if raw and len(by_name[raw])>1:row['possible_files']=[m['source_path'] for m in by_name[raw]]
            if direct and direct['file_id'] in inventory:check_clip(root,row)
            rows.append({k:v for k,v in row.items() if v is not None})
    return rows


def write_handoff(out, inv, manifest, annotations):
    root=Path(out)
    rows={m['file_id']:m for m in manifest if m.get('file_id') and accessible(m)}
    marks=[]
    keys=('annotation_id','pdf_subject','pdf_nm','pdf_xref','file','path','file_sha256','doc_id','type','page','page_rotation',
          'coordinate_space','page_cropbox','rect','quad_points','anchored_text','content','color','meaning','nearby_lines',
          'duplicate_of','version_check','anchor_check','anchor_fix','position')
    for a in annotations:
        f=rows.get(a.get('file'))
        if f is None:continue
        marks.append({**{k:a[k] for k in keys if a.get(k) not in ('',[],None)},'file_role':f.get('role'),'edition':f.get('version_label','')})
    events=build_events(inv,manifest)
    by_file=defaultdict(list)
    for event in events:
        if event.get('file_id'):by_file[event['file_id']].append(event.get('event_id') or event['source_record'])
        if event.get('clip_id') and event.get('file_id') and event.get('anchor_status')=='verified_dom_quote':
            exact=[m['annotation_id'] for m in marks if m.get('file')==event['file_id'] and
                   event.get('quote') and event['quote'] in (m.get('anchored_text') or '')]
            if len(exact)==1:event['linked_mark']=exact[0]
    for mark in marks:
        mark['same_file_reading_events']=by_file.get(mark.get('file'),[])
    name='annotation_handoff.json'
    (root/name).write_text(json.dumps({'coordinates':'Unrotated page points from top left; nearby lines are context, not selected text.',
                    'marks':marks,'reading_events':events},indent=2,ensure_ascii=False)+'\n')
    return name,{'file':name,'marks':len(marks),'reading_events':len(events),
                 'review_events':[r.get('event_id') or r['source_record'] for r in events if r['disposition']=='needs_source_review']}
