"""Resolve panel-local XRD annotation roles against the supplied measurement metadata."""
from collections import defaultdict
import math
import re


def token(value):
    return re.sub(r'[\W_]+','-',str(value).casefold()).strip('-')


def escape(value):
    return str(value).replace('~','~0').replace('/','~1')


def select(row, fields):
    return next((key for key in fields if key in row and row[key] is not None),None)


def records(data, keys, single=False):
    key=select(data, keys)
    if key is None:
        return []
    raw=data[key]
    base='/'+escape(key)
    if single and isinstance(raw,dict) and any(k in raw for k in ('number','card_number','card_id','id','pdf_number','label')):
        return [(raw.get('id',key),raw,base)]
    entries=enumerate(raw) if isinstance(raw,list) else raw.items() if isinstance(raw,dict) else []
    return [(row.get('id',row.get('key',idx)),row,base+'/'+escape(idx)) for idx,row in entries if isinstance(row,dict)]


def index(rows):
    groups=defaultdict(list)
    for key,record,base in rows:
        groups[token(key)].append((record,base))
    return {k:v[0] for k,v in groups.items() if k and len(v)==1}


def value_text(element):
    return ''.join(child.data if child.nodeType in (3,4) else value_text(child)
                   if child.nodeType==1 and child.localName=='tspan' else '' for child in element.childNodes).strip()


def name_parts(element,panels):
    """Resolve panel ownership using declarations, group ancestry or an exact ID prefix."""
    identifier=token(element.getAttribute('id'))
    candidate=element
    panel=None
    while candidate.nodeType==1:
        group=token(candidate.getAttribute('data-panel'))
        if not group and candidate.localName=='g':
            group=re.sub('^panel-','',token(candidate.getAttribute('id')))
        if group in panels:
            panel=group
            break
        candidate=candidate.parentNode
    for key in sorted(panels,key=len,reverse=True):
        for prefix in ('panel-'+key+'-',key+'-'):
            if identifier.startswith(prefix):
                if panel is not None and panel!=key:
                    raise ValueError('ID prefix and SVG group disagree about the panel.')
                return key,identifier[len(prefix):]
    return panel,identifier


def axis_data(record,base):
    field=select(record,('x_axis','xaxis','two_theta_axis'))
    if field and isinstance(record[field],dict):
        return record[field],base+'/'+field
    return record,base


def limits_for(panel):
    if not panel:
        return None
    record,base=axis_data(*panel)
    key=select(record,('x_limits','x_range','two_theta_range','range_deg','limits','range'))
    if not key or not isinstance(record[key],(list,tuple)) or len(record[key])!=2:
        return None
    low,high=map(float,record[key])
    if not math.isfinite(low) or not math.isfinite(high) or low==high:
        raise ValueError('Invalid panel angle range.')
    return min(low,high),max(low,high),base+'/'+key


def angle_format(text):
    """Keep the local printed precision, units, punctuation and optional axis prefix."""
    m=re.fullmatch(r'((?:2[θΘ]|2\s*theta|two[ -]theta)?\s*[:=]?\s*)[+−-]?\d+(\.\d+)?(\s*(?:°|deg\.?|degrees?)?)',text,re.I)
    if not m:
        raise ValueError('Supply the display format for this compound angular label.')
    digits=len((m[2] or '')[1:])
    return m[1]+'{:.'+str(digits)+'f}'+m[3]


def card_format(text,number):
    """Keep standard card prefixes and their local separators when the ID alone is supplied."""
    prefix=r'(?:(?:reference|ref\.?|standard|pdf|jcpds|icdd|card|no\.?)(?:[\s:#]+))+'
    m=re.match(prefix,text,re.I)
    if not m or re.match(prefix,str(number),re.I):
        return '{}'
    return m[0]+'{}'


def position(row):
    key=select(row,('two_theta_deg','two_theta','2theta','angle_deg','position_deg','angle','position','x','value'))
    if not key:
        raise ValueError('No explicit numerical angle field.')
    return row[key],'/'+key


def peak(record,base,panel,element):
    key=select(record,('peaks_deg','peaks','peak_positions','two_theta_deg','peak_positions_deg'))
    if key is None:
        raise ValueError('Peak positions were not supplied for this identity.')
    values=record[key]
    seq=enumerate(values) if isinstance(values,list) else values.items() if isinstance(values,dict) else [(None,values)]
    window=limits_for(panel)
    valid=[]
    for idx,value in seq:
        source=base+'/'+key+('/'+escape(idx) if idx is not None else '')
        if isinstance(value,dict):
            value,suffix=position(value)
            source+=suffix
        angle=float(value)
        if math.isfinite(angle) and (window is None or window[0]<=angle<=window[1]):
            valid.append(source)
    if len(valid)!=1:
        raise ValueError(f'Found {len(valid)} candidate peaks in this panel. Bind the exact peak from the original metadata.')
    rule='The source identifies one peak within the panel angle range.' if window else 'The source gives one peak for this series.'
    return dict(source=valid[0],format=angle_format(value_text(element)),reason=rule,
                context=['data.json#'+window[2]] if window else [])


def tick_bindings(items,panel):
    """Calibrate a complete tick row by position. Never trust the old printed number."""
    source,base=axis_data(*panel)
    key=select(source,('ticks_deg','xticks','x_ticks','tick_values','ticks'))
    if key is None or not isinstance(source[key],list) or len(source[key])!=len(items):
        raise ValueError('A complete angular tick row and its data array are required.')
    if len({id(el.parentNode) for _,el in items})!=1 or any(el.hasAttribute('transform') for _,el in items):
        raise ValueError('Tick elements use different coordinate systems. Supply explicit bindings.')
    xvalues=[float(el.getAttribute('x')) for _,el in items]
    if len(set(xvalues))!=len(items):
        raise ValueError('Cannot distinguish the horizontal positions of these tick labels.')
    ticks=[]
    for i,v in enumerate(source[key]):
        ptr=f'{base}/{key}/{i}'
        suffix=''
        if isinstance(v,dict):
            if 'label' in v:
                v,suffix=v['label'],'/label'
            else:
                v,suffix=position(v)
        ticks.append((v,ptr+suffix))
    if len(items)>1:
        numeric=[float(re.sub(r'\s*(?:°|deg\.?|degrees?)$','',str(v),flags=re.I)) for v,_ in ticks]
        if not all(math.isfinite(t) for t in numeric+xvalues) or not (all(a<b for a,b in zip(numeric,numeric[1:])) or all(a>b for a,b in zip(numeric,numeric[1:]))):
            raise ValueError('Tick order must be unambiguous.')
        left,right=min(xvalues),max(xvalues)
        for x,num in zip(sorted(xvalues),numeric):
            projected=left+(right-left)*(num-numeric[0])/(numeric[-1]-numeric[0])
            if abs(projected-x)>max(1,(right-left)*.004):
                raise ValueError('Tick positions and the supplied linear scale disagree.')
    rows=[]
    for (_, (identifier,el)),(v,ptr) in zip(sorted(zip(xvalues,items)),ticks):
        row=dict(id=identifier,field='text',source=ptr,reason='The tick label must match its position in this panel’s supplied angular scale.')
        if isinstance(v,(float,int)):
            row['format']=angle_format(value_text(el))
            if float(re.sub(r'\s*(?:°|deg\.?|degrees?)$','',row['format'].format(v),flags=re.I))!=v:
                raise ValueError('Existing tick precision cannot display the supplied angular scale.')
        rows.append(row)
    return rows


def discover(data,elements,skip):
    panels=index(records(data,('panels','subplots')))
    samples=index(records(data,('samples','specimens','series')))
    cards=index(records(data,('reference','references','cards','reference_cards','standard_cards'),single=True))
    ticks=defaultdict(list)
    bindings=[]
    unresolved=[]
    for identifier,el in elements.items():
        if identifier in skip or el.localName not in ('text','tspan','rect','line','path','polyline','circle'):
            continue
        try:
            panel_id,local=name_parts(el,panels)
            panel=panels.get(panel_id)
            role=token(el.getAttribute('data-role'))
            sample=token(el.getAttribute('data-sample') or el.getAttribute('data-sample-id'))
            text=el.localName in ('text','tspan')
            if text and panel and (re.fullmatch(r'(?:x-?)?tick(?:-label)?-\d+',local) or role in ('x-tick','x-tick-label')):
                ticks[panel_id].append((identifier,el))
                continue
            if text and (local in ('card','card-label','reference-card','reference-label','pdf-label','pdf-card','reference-peak','ref-peak','standard-peak') or role in ('reference-peak','card-label')):
                if len(cards)!=1:
                    raise ValueError('Specify which reference record supplies this label.')
                record,base=next(iter(cards.values()))
                if local.endswith('-peak') or role=='reference-peak':
                    b=peak(record,base,panel,el)
                    b['reason']='Reference annotation. '+b['reason']
                else:
                    key=select(record,('card_number','card_id','pdf_number','number','id','label'))
                    if not key:
                        raise ValueError('The standard card has no identifier field.')
                    b=dict(source=base+'/'+key,format=card_format(value_text(el),record[key]),
                           reason='The printed identifier must match the supplied standard card.')
                bindings.append(dict(id=identifier,field='text',**b))
                continue
            match=re.fullmatch(r'(legend-swatch|legend-line|legend-label|sample-label|sample-name|trace-label|peak-label|peak|swatch|legend|sample|key)-(.+)',local)
            if match:
                role=role or match[1]
                sample=sample or match[2]
            if not role or sample not in samples:
                continue
            record,base=samples[sample]
            if text and role in ('peak','peak-label','sample-peak'):
                b=peak(record,base,panel,el)
                b['reason']='Measured specimen annotation. '+b['reason']
                bindings.append(dict(id=identifier,field='text',**b))
            elif text and role in ('legend','legend-label','sample-label','sample','sample-name','trace-label'):
                key=select(record,('display','display_name','label','name','sample_name'))
                if key:
                    bindings.append(dict(id=identifier,field='text',source=base+'/'+key,
                                         reason='The label must identify the specimen assigned to this series.'))
            elif not text and role in ('legend-swatch','legend-line','key','swatch','legend'):
                key=select(record,('color','colour','stroke','line_color'))
                if key:
                    field='fill' if el.localName in ('rect','circle') else 'stroke'
                    bindings.append(dict(id=identifier,role='legend-swatch',field=field,source=base+'/'+key,
                                         reason='The legend key must use the color assigned to this specimen.'))
        except (ValueError,TypeError,IndexError) as exc:
            unresolved.append(dict(element=identifier,reason=str(exc)))
    for panel_id,items in ticks.items():
        try:
            bindings.extend(tick_bindings(items,panels[panel_id]))
        except (ValueError,TypeError,IndexError) as exc:
            unresolved.append(dict(elements=[name for name,_ in items],reason=str(exc)))
    return bindings,unresolved
