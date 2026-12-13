"""Digitize line and stick series from a raster and its independent axis metadata."""
import argparse
import csv
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PIL import ImageColor
from scripts.axis_image import Recover, runs, ocr
from scripts.gaps import classify, summarize
from scripts.metadata import normalize, discover, legend_swatches
from scripts.scale import Scale, axis_metadata, first

SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)


def box(values):
    if isinstance(values, dict):
        if "width" in values and "height" in values:
            x, y = first(values, ["left","x"]), first(values, ["top","y"])
            return [x, y, x + values["width"], y + values["height"]]
        return [first(values, names) for names in (["left","x0","xmin","x_min"], ["top","y0","ymin","y_min"],
                                                   ["right","x1","xmax","x_max"], ["bottom","y1","ymax","y_max"])]
    return values


def ink_mask(im, rgb, tolerance, exclusions):
    a=im.astype(float)
    mask=np.sum((a-np.asarray(rgb))**2,axis=2)<=tolerance**2
    for item in exclusions:
        x0,y0,x1,y1=map(round,box(item))
        mask[max(0,y0):y1+1,max(0,x0):x1+1]=False
    return mask


def line_points(mask):
    pieces=[];piece=[];prev=None
    for x in range(mask.shape[1]):
        blocks=runs(mask[:,x])
        if not blocks or (prev is None and len(blocks)>1):
            if piece:pieces.append(piece)
            piece=[];prev=None;continue
        midpoints=[(lo+hi)/2 for lo,hi in blocks]
        prev=midpoints[0] if prev is None else min(midpoints,key=lambda m:abs(m-prev))
        piece.append((x,prev))
    if piece:pieces.append(piece)
    return pieces


def stick_points(mask, baseline, min_height):
    occupied=np.nonzero(mask.any(axis=0))[0]
    if not len(occupied):return [],baseline,"no observed sticks"
    heights=np.zeros(mask.shape[1])
    for x in occupied:
        ys=np.flatnonzero(mask[:,x])
        heights[x]=ys[-1]-ys[0]+1
    groups=[]
    for x0,x1 in runs(heights>=min_height):
        ys=np.flatnonzero(mask[:,x0:x1+1].any(axis=1))
        groups.append(((x0+x1)/2,int(ys[0]),int(ys[-1])))
    basis="metadata or lower frame"
    if len(groups)>=3:
        ends=np.asarray([[lo,hi] for _,lo,hi in groups])
        med=np.median(ends,axis=0)
        shared=np.mean(abs(ends-med)<=2.5,axis=0)
        side=int(np.argmax(shared))
        # A common endpoint across sticks of visibly different heights is the
        # source baseline, even when an input value was mapped to the wrong side.
        if shared[side]>=.8 and shared[1-side]<=.6:
            baseline=float(med[side]);basis="shared visible endpoints"
    result=[[(x,max((lo,hi),key=lambda y:abs(y-baseline))) ] for x,lo,hi in groups]
    return result,baseline,basis


def element(parent, tag, **attrs):
    return ET.SubElement(parent,f"{{{SVG}}}{tag}",{k.replace('_','-'):str(v) for k,v in attrs.items()})


def label(svg,x,y,text,anchor='middle',**attrs):
    el=element(svg,'text',x=x,y=y,text_anchor=anchor,font_size=13,**attrs);el.text=str(text)
    return el


def align_layers(svg, layers, raster, left, top, observed_order):
    """At inferred line/stick crossings, read which ink is visible in the original pixels."""
    edges = set(observed_order)
    observations = []
    for curve_index, curve in enumerate(layers):
        if curve["sticks"]:
            continue
        curve_x = sorted((x, y) for piece in curve["pieces"] for x, y in piece)
        if len(curve_x) < 3:
            continue
        xs, ys = np.asarray(curve_x).T
        for stick_index, stick in enumerate(layers):
            if not stick["sticks"] or curve["rgb"] == stick["rgb"]:
                continue
            votes = [0, 0]
            for piece in stick["pieces"]:
                x, tip_y = piece[0]
                # Use ink on either side as independent witnesses to where the trace crosses.
                lo, hi = np.searchsorted(xs, [x-2, x+2])
                if lo < 1 or hi >= len(xs) or xs[hi]-xs[lo-1] > 12:
                    continue
                y = float(np.interp(x, [xs[lo-1],xs[hi]], [ys[lo-1],ys[hi]]))
                if not min(tip_y,stick["base"])+1 < y < max(tip_y,stick["base"])-1:
                    continue
                row, col = round(top+y), round(left+x)
                pixel = raster[row, col]
                distances = [np.linalg.norm(pixel-color) for color in (curve["rgb"],stick["rgb"])]
                if min(distances) <= 65 and abs(distances[0]-distances[1]) >= 30:
                    votes[int(distances[1] < distances[0])] += 1
            if max(votes) >= 2 and max(votes) >= 2*min(votes)+1:
                front, back = (curve_index, stick_index) if votes[0] > votes[1] else (stick_index, curve_index)
                edges.add((back,front))
            observations.append({"line":curve["name"],"sticks":stick["name"],"visible_line":votes[0],"visible_stick":votes[1]})
    remaining = list(range(len(layers)))
    order = []
    while remaining:
        choices = [i for i in remaining if not any(b==i and a in remaining for a,b in edges)]
        if not choices:
            # A chart can have locally changing occlusions. Keep its supplied order in a cycle.
            order.extend(remaining)
            break
        pick=choices[0]
        remaining.remove(pick)
        order.append(pick)
    for i in order:
        group=layers[i]["group"]
        svg.remove(group)
        svg.append(group)
    return observations


def source_title(r,meta,entries):
    if meta.get('title'):return str(meta['title']),'metadata'
    if r.y0<15:return '','absent'
    words=ocr(r.im.crop((max(r.x0-4,0),0,min(r.W,r.x1+4),r.y0-6)),psm=11,scale=2)
    rows={}
    for w in words:
        if w['conf']>=65:rows.setdefault(w['line'],[]).append(w)
    names=[str(first(e,['name','label','id'],'')).casefold() for e in entries]
    for line in sorted(rows.values(),key=lambda line:min(w['y0'] for w in line)):
        val=' '.join(w['text'] for w in sorted(line,key=lambda w:w['x0']))
        if len(val)>=6 and not any(n and n in val.casefold() for n in names) and any(c.isalpha() for c in val):
            return val,'source OCR'
    return '','unread or not stated'


def digitize(image_path, meta_path, output, case_path=None, overrides=None):
    meta=json.loads(meta_path.read_text())
    if overrides is not None:meta.update(json.loads(overrides.read_text()))
    meta=normalize(meta)
    bounds=box(first(meta,["plot_box","plot_bounds","plot_bbox","bounds","plot_area"]))
    if bounds is not None and (not isinstance(bounds,(list,tuple)) or len(bounds)!=4 or any(v is None for v in bounds)):
        bounds=None
    opt={"plot_box":bounds} if bounds is not None else {}
    r=Recover(image_path,opt)
    r.frame()
    left,top,right,bottom=r.x0,r.y0,r.x1,r.y1
    if not (0<=left<right<r.W and 0<=top<bottom<r.H):raise ValueError("Plot bounds fall outside raster.")
    sx,sy=(Scale(axis_metadata(meta,n),n,r) for n in ("x","y"))
    width,height=right-left,bottom-top
    xoff,yoff=90,42
    entries=meta.get("series",meta.get("data_series",[]))
    if isinstance(entries,dict):entries=[dict(spec,name=name) for name,spec in entries.items()]
    if not entries:raise ValueError("Supply the series names, marks and colors from the metadata.")
    legend_width=max(145,20+8*max(len(str(first(spec,['name','label','id','series_name'],''))) for spec in entries))
    full_width=xoff+width+legend_width
    full_height=max(height+yoff+70,len(entries)*22+60)
    svg=ET.Element(f"{{{SVG}}}svg",{"viewBox":f"0 0 {full_width} {full_height}","width":str(full_width),"height":str(full_height)})
    element(svg,'rect',x=xoff,y=yoff,width=width,height=height,fill='white',stroke='#333')
    title,title_source=source_title(r,meta,entries)
    if title:label(svg,xoff+width/2,23,title)
    label(svg,xoff+width/2,yoff+height+49,sx.label)
    label(svg,0,0,sy.label,transform=f'translate(20 {yoff+height/2}) rotate(-90)')
    for tick in sx.ticks:
        x=xoff+sx.pixel(tick)-left
        element(svg,'line',x1=x,y1=yoff+height,x2=x,y2=yoff+height+5,stroke='#333')
        label(svg,x,yoff+height+21,sx.display[tick],data_axis='x',data_value=f'{tick:.15g}')
    for tick in sy.ticks:
        y=yoff+sy.pixel(tick)-top
        element(svg,'line',x1=xoff-5,y1=y,x2=xoff,y2=y,stroke='#333')
        label(svg,xoff-8,y+4,sy.display[tick],'end',data_axis='y',data_value=f'{tick:.15g}')
    auto_exclude=legend_swatches(r,entries) if not meta.get('legend_box') else []
    rows=[];counts={};flags=[];layers=[];bases={}
    for n,spec in enumerate(entries):
        name=str(first(spec,['name','label','id','series_name'],f'Series {n+1}'))
        if name in counts:raise ValueError('Repeated series name: '+name)
        color=first(spec,['color','colour','rgb','hex','color_rgb'])
        rgb=ImageColor.getrgb(color)[:3] if isinstance(color,str) else tuple(color)
        if len(rgb)!=3:raise ValueError('A series needs an RGB color')
        hexc='#%02x%02x%02x'%tuple(rgb)
        masks=list(meta.get('exclude',[]))+list(spec.get('exclude',[]))+auto_exclude
        if meta.get('legend_box'):masks.append(meta['legend_box'])
        mask=ink_mask(r.a,rgb,float(spec.get("tolerance",45)),masks)[top:bottom+1,left:right+1]
        kind=str(first(spec,['type','mark','kind','chart_type'],meta.get('chart_type','line'))).lower()
        sticks=any(word in kind for word in ('stick','stem','bar','vertical','vline','竖棒'))
        base=sy.pixel(float(spec['baseline']))-top if 'baseline' in spec else height
        if sticks:
            pieces,base,basis=stick_points(mask,base,float(spec.get('min_height_px',3)))
            bases[name]={'source_pixel_y':round(top+base,3),'value':sy.value(top+base),'method':basis}
        else:pieces=line_points(mask)
        group=element(svg,'g',id=f'series-{n+1}',data_series=name,stroke=hexc,fill='none')
        for piece in pieces:
            for x,y in piece:rows.append((name,sx.value(left+x),sy.value(top+y)))
            if sticks:
                x,y=piece[0]
                element(group,'line',x1=xoff+x,x2=xoff+x,y1=yoff+base,y2=yoff+y,stroke_width=2)
            elif len(piece)==1:
                x,y=piece[0];element(group,'circle',cx=xoff+x,cy=yoff+y,r=1,fill=hexc)
            else:
                coords=' '.join(f'{xoff+x:.2f},{yoff+y:.2f}' for x,y in piece)
                element(group,'polyline',points=coords,stroke_width=2)
        layers.append(dict(name=name, group=group, rgb=tuple(rgb), sticks=sticks, pieces=pieces, base=base))
        counts[name]=sum(map(len,pieces))
        if not counts[name]:flags.append('No matching evidence pixels for '+name)
        lx,ly=xoff+width+12, yoff+15+n*22
        element(svg,'line',x1=lx,x2=lx+20,y1=ly,y2=ly,stroke=hexc,stroke_width=2)
        label(svg,lx+26,ly+4,name,'start')
    source_note=first(meta,['source_note','source_notes','annotation_note','notes'],'')
    if not isinstance(source_note,str):source_note=json.dumps(source_note,ensure_ascii=False)
    rects=[box(v) for v in meta.get('exclude',[])]
    if meta.get('legend_box'):rects.append(box(meta['legend_box']))
    gaps,back_front,bridges=classify(layers,r.a[top:bottom+1,left:right+1],left,top,sx,source_note,rects)
    for i,j,xa,ya,xb,yb in bridges:
        # A native display connector is always behind the observed foreground.
        # The CSV still ends at the last observed pixel on either side.
        if meta.get('display_interpolation')=='mark_occluded' and (j,i) not in back_front:
            element(layers[i]['group'],'line',x1=xoff+xa,y1=yoff+ya,x2=xoff+xb,y2=yoff+yb,
                    stroke_width=1.4,stroke_dasharray='2 3',data_geometry='interpolated-display-connector',data_provenance='estimated between visible endpoints')
    crossing_evidence=align_layers(svg,layers,r.a,left,top,back_front)
    notes=summarize(gaps,source_note,any(layer['sticks'] for layer in layers))
    output.mkdir(parents=True,exist_ok=True)
    with (output/'data.csv').open('w',newline='') as h:
        w=csv.writer(h);w.writerow(['series','x','y']);w.writerows(rows)
    ET.ElementTree(svg).write(output/'figure.svg',encoding='utf-8',xml_declaration=True)
    manifest=meta
    case_file=case_path or (meta_path.parent/'case.json')
    if case_file.is_file():manifest=json.loads(case_file.read_text())
    result={'case_id':manifest.get('case_id',meta.get('case_id',image_path.stem)),
            'data':'data.csv','figure':'figure.svg','notes':notes,
            'status':'partial' if flags else 'complete','artifacts':['data.csv','figure.svg'],
            'result':{'data':'data.csv','figure':'figure.svg','series_points':counts},
            'evidence':{'raster':image_path.name,'metadata':meta_path.name,'x_anchors':sx.anchors,'y_anchors':sy.anchors,'crossing_observations':crossing_evidence},
            'limitations':flags+['Values are estimates from visible ink.'],
            'uncertainties':flags+['Coordinates are readings of visible raster ink.']}
    reopened=ET.parse(output/'figure.svg').getroot()
    checks={};tick_evidence={}
    for axis,scale in [('x',sx),('y',sy)]:
        labels=[el for el in reopened if el.get('data-axis')==axis and el.tag==f'{{{SVG}}}text']
        actual=[(float(el.get('data-value')),el.text) for el in labels]
        tick_evidence[axis]=[dict(label=el.text,value=float(el.get('data-value')),source_pixel=round(scale.pixel(float(el.get('data-value'))),3),
                                  svg_pixel=float(el.get(axis))) for el in labels]
        origin=(xoff-left) if axis=='x' else (yoff-top+4)
        checks[axis+'_tick_positions']=all(abs(rec['svg_pixel']-origin-rec['source_pixel'])<.01 for rec in tick_evidence[axis])
        expected=[(v,scale.display[v]) for v in scale.ticks]
        checks[axis+'_ticks_editable']=len(actual)==len(expected) and all(
            math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-15) and t==u for (a,t),(b,u) in zip(actual,expected))
    contract=manifest.get('output_contract',{})
    if isinstance(contract,dict) and 'required' in contract and isinstance(contract['required'],list):
        wanted=set(contract['required'])
    elif isinstance(contract,dict) and 'properties' in contract:
        wanted=set(contract.get('required',contract['properties']))
    elif isinstance(contract,dict):
        wanted=set(contract)
    elif isinstance(contract,list):
        wanted={field for field in contract if isinstance(field,str)}
    else:wanted=set()
    exports={'data_file':'data.csv','figure_file':'figure.svg','outputs':['data.csv','figure.svg'],
             'sources':[image_path.name,meta_path.name], 'warnings':list(flags)}
    exports.update(data_csv='data.csv',csv='data.csv',figure_svg='figure.svg',svg='figure.svg',summary=notes,
                   series_counts=counts,gaps=gaps,source_image=image_path.name,calibration={'x':sx.anchors,'y':sy.anchors})
    result.update({k:v for k,v in exports.items() if k in wanted})
    descriptors=contract.get('properties',contract) if isinstance(contract,dict) else {}
    note_type=descriptors.get('notes',{})
    if isinstance(note_type,dict) and note_type.get('type')=='array':
        result['notes']=[notes]
    missing=wanted-set(result)
    with (output/'data.csv').open(newline='') as handle:
        table=csv.reader(handle)
        checks['csv_header']=next(table,None)==['series','x','y']
        checks['csv_rows']=sum(1 for row in table)==sum(counts.values())
    checks['series_have_ink']=all(counts.values())
    checks['editable_series']=all(any(e.tag.rsplit('}',1)[-1] in ('polyline','line','circle') for e in g)
                                  for g in reopened if g.get('data-series'))
    result['evidence'].update(stick_baselines=bases,inferred_legend_swatches=auto_exclude,gaps=gaps,native_ticks=tick_evidence,title=title,title_source=title_source,
                              geometry_policy='Explicitly requested, dashed and labelled interpolation behind observed foreground series. CSV remains visible-only.' if meta.get('display_interpolation')=='mark_occluded' else 'Every recoverable line segment ends at its last observed pixel. The SVG and CSV preserve all gaps.',
                              metadata_overrides=overrides.name if overrides else None,plot_box=list(map(int,[left,top,right,bottom])),
                              frame_method='metadata' if bounds is not None else 'source raster',
                              axes={n:{'method':scale.method,'orientation_evidence':scale.orientation,'printed_pixel_values':scale.printed,'max_residual_px':round(scale.error,4),
                                       'tick_labels':[scale.display[v] for v in scale.ticks]} for n,scale in [('x',sx),('y',sy)]},
                              checks=checks)
    if 'validation' in missing:
        result['validation']=checks;missing.remove('validation')
    finished=all(checks.values()) and not missing and not flags
    if not finished:result['status']='partial'
    (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return {'state':'COMPLETE' if finished else 'REVIEW','notes':notes,'files':['data.csv','figure.svg','result.json'],
            'series_points':counts,'y_top':sy.value(top),'y_bottom':sy.value(bottom),'y_scale':'log' if sy.logarithmic else 'linear/relative','y_direction_evidence':sy.orientation,'y_printed_pixel_values':sy.printed,'stick_baselines':bases,'legend_keys_removed':len(auto_exclude),'x_ticks':[sx.display[v] for v in sx.ticks],
            'y_ticks':[sy.display[v] for v in sy.ticks],'crossings':crossing_evidence,
            'missing_contract_fields':sorted(missing),'issues':flags+[k for k,v in checks.items() if not v]}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('paths',nargs='*',type=Path)
    p.add_argument('--case-dir',type=Path);p.add_argument('--out',type=Path);p.add_argument('--overrides',type=Path)
    args=p.parse_args()
    try:
        if args.case_dir and args.out and not args.paths:
            im,meta,case=discover(args.case_dir);out=args.out
        elif len(args.paths)==3 and not args.case_dir:
            im,meta,out=args.paths;case=None
        else:p.error('Give IMAGE META OUTPUT or --case-dir INPUT --out OUTPUT.')
        receipt=digitize(im,meta,out,case,args.overrides)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        p.exit(2,f'Calibration or input requires review: {exc}\n')
    print(json.dumps(receipt,ensure_ascii=False))
