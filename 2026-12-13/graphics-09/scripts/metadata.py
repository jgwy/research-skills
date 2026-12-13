"""Normalize chart metadata labels, keeping physical observations separate from display labels."""
import json,re
from pathlib import Path
from PIL import ImageColor
import numpy as np
from .axis_image import label_components

def norm(k):return re.sub(r'[^a-z0-9]+','',str(k).lower())

def get(d,names,default=None):
    if not isinstance(d,dict):return default
    fields={norm(k):v for k,v in d.items()}
    return next((fields[norm(k)] for k in names if norm(k) in fields and fields[norm(k)] is not None),default)


def scaffold(m):
    result=dict(m)
    for name in ('figure','chart','plot','metadata'):
        inner=get(m,[name],{})
        if isinstance(inner,dict):
            for k,v in inner.items():result.setdefault(k,v)
    return result


def normalize(meta):
    m=scaffold(meta)
    axes=get(m,['axes','axis','coordinate_system'],{})
    out=dict(m)
    for code,word in [('x','horizontal'),('y','vertical')]:
        names=[code+'_axis',code+'axis',word+'_axis',word,code,'abscissa' if code=='x' else 'ordinate']
        raw=get(m,names,get(axes,names,{}))
        raw={'label':raw} if isinstance(raw,str) else dict(raw or {})
        for key,aliases in [('label',['label','name','title','quantity','axis_label','variable']),
                            ('units',['unit','units','axis_units']),('scale',['scale','type','transform','axis_type','scale_type']),
                            ('ticks',['ticks','tick_values','major_ticks','tick_labels','tick_marks','graduations']),
                            ('range',['range','limits','domain','bounds'])]:
            v=get(raw,aliases,get(m,[code+'_'+a for a in aliases]+[word+'_'+a for a in aliases]))
            if v is not None:raw[key]=v
        if isinstance(raw.get('scale'),dict):
            raw['scale']=get(raw['scale'],['type','kind','name','base'],'linear')
        sc=str(raw.get('scale','linear')).casefold()
        if re.search(r'\blog|^log|对数',sc):raw['scale']='log'
        elif re.search(r'fraction|relative|normalized|proport|百分比|相对',sc):raw['scale']='relative' if 'percent' not in sc else 'percent'
        out[code+'_axis']=raw
    entries=get(m,['series','data_series','legend_entries','datasets','traces','signals','curves'],get(m,['legend'],[]))
    if isinstance(entries,dict):
        nested=get(entries,['entries','series','items'])
        entries=nested if nested is not None else [dict(v,name=k) if isinstance(v,dict) else dict(name=k,color=v) for k,v in entries.items()]
    out['series']=[]
    for item in entries or []:
        if not isinstance(item,dict):continue
        v=dict(item);style=get(v,['style','appearance'],{})
        for field,aliases in [('name',['name','display_name','display','label','id','series_name','series']),
                              ('color',['color','colour','rgb','hex','color_rgb','ink','stroke','stroke_color']),
                              ('type',['type','mark','kind','geometry','chart_type','mark_type','shape'])]:
            a=get(v,aliases,get(style,aliases))
            if a is not None:v[field]=a
        col=v.get('color')
        if isinstance(col,dict):v['color']=[get(col,[k,long]) for k,long in [('r','red'),('g','green'),('b','blue')]]
        if isinstance(v.get('color'),(list,tuple)):
            c=v['color'][:3]
            if any(isinstance(x,float) for x in c) and max(c)<=1:c=[round(x*255) for x in c]
            v['color']=[int(x) for x in c]
        if not v.get('name') or not v.get('color'):raise ValueError('A series needs an attested legend label and color.')
        out['series'].append(v)
    out['title']=get(m,['title','chart_title','figure_title','archive_title'],'')
    out['source_note']=get(m,['source_note','source_notes','record_note','annotation_note','notes'],'')
    return out


def discover(folder):
    case=folder/'case.json'
    doc=json.loads(case.read_text()) if case.is_file() else {}
    materials=doc.get('materials') or doc.get('files') or []
    if isinstance(materials,dict):materials=list(materials.values())
    declared=set()
    for m in materials:
        s=m if isinstance(m,str) else get(m,['path','file','filename','material'])
        if isinstance(s,str):declared.add((folder/s).resolve())
    files=[p for p in folder.rglob('*') if p.is_file()]
    def select(group,kind):
        chosen=[p for p in group if p.resolve() in declared] or group
        if len(chosen)!=1:raise ValueError(f'Choose one {kind} by giving IMAGE META OUTPUT explicitly.')
        return chosen[0]
    img=select([p for p in files if p.suffix.lower() in ('.png','.jpg','.jpeg')],'raster')
    metadata=[]
    for f in files:
        if f==case or f.suffix.lower()!='.json':continue
        try:
            d=json.loads(f.read_text())
            if isinstance(d,dict) and normalize(d)['series']:metadata.append(f)
        except (ValueError,TypeError,KeyError,AttributeError):continue
    return img,select(metadata,'axis and series metadata file'),case


def adjacent_lettering(gray, component):
    """Find ink clusters immediately to the right of a legend specimen."""
    height,width=gray.shape
    y=round(component['cy'])
    half_height=max(8,min(24,round(height*0.028)))
    x0=component['x1']+2
    x1=min(width,x0+max(50,round(width*0.13)))
    crop=gray[max(0,y-half_height):min(height,y+half_height+1),x0:x1]
    if not crop.size or crop.sum()<12:
        return None
    # A gridline or a single tick has no sequence of separated glyph strokes.
    occupied=(crop.sum(axis=0)>=2)
    if np.count_nonzero(occupied)<6 or np.count_nonzero(occupied[1:]!=occupied[:-1])<3:
        return None
    return x0+int(np.flatnonzero(occupied)[0])


def shared_baseline(components):
    """Use a common end of different-height marks to protect real short observations."""
    tall=[c for c in components if c['y1']-c['y0']>=3 and c['x1']-c['x0']<=12]
    if len(tall)<3:
        return None
    bounds=np.asarray([(c['y0'],c['y1']) for c in tall])
    medians=np.median(bounds,axis=0)
    support=np.mean(np.abs(bounds-medians)<=3,axis=0)
    side=int(np.argmax(support))
    if support[side]>=0.65 and support[1-side]<0.6:
        return float(medians[side])
    return None


def legend_swatches(r,entries):
    """Isolate labeled, aligned horizontal and vertical specimens across series."""
    image=r.a[r.y0:r.y1+1,r.x0:r.x1+1]
    neutral=(image.max(2)<155)&((image.max(2)-image.min(2))<47)
    h,w=neutral.shape
    keys=[]
    for index,series in enumerate(entries):
        color=series['color']
        rgb=ImageColor.getrgb(color)[:3] if isinstance(color,str) else color
        mask=np.linalg.norm(image-np.asarray(rgb),axis=2)<float(series.get('tolerance',45))
        parts=label_components(mask)
        mark=str(get(series,['type','mark','kind','chart_type'],'line')).casefold()
        sticks=any(k in mark for k in ('stick','stem','bar','vertical','vline','竖棒'))
        baseline=shared_baseline(parts) if sticks else None
        for c in parts:
            cw=c['x1']-c['x0']+1
            ch=c['y1']-c['y0']+1
            horizontal=6<=cw<=0.18*w and ch<=max(7,0.018*h) and cw>=3*ch
            vertical=sticks and 6<=ch<=0.22*h and cw<=max(8,0.02*w) and ch>=2.5*cw
            if not (horizontal or vertical):
                continue
            if vertical and baseline is not None and min(abs(c[k]-baseline) for k in ('y0','y1'))<=3:
                continue
            text_start=adjacent_lettering(neutral,c)
            if text_start is not None:
                keys.append((index,c,text_start))
    boxes=[]
    for index,c,start in keys:
        for other,k,start2 in keys:
            if other==index:
                continue
            side_by_side=abs(c['cy']-k['cy'])<=5 and abs(c['cx']-k['cx'])>25
            stacked=(abs(c['cx']-k['cx'])<=max(6,0.012*w)
                     and abs(start-start2)<=max(9,0.014*w)
                     and 3<abs(c['cy']-k['cy'])<max(50,0.19*h))
            if side_by_side or stacked:
                boxes.append([int(r.x0+c['x0']-1),int(r.y0+c['y0']-1),
                              int(r.x0+c['x1']+1),int(r.y0+c['y1']+1)])
                break
    return boxes
