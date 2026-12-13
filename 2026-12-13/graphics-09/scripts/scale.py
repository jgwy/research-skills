"""Axis metadata, tick detection and calibrated numeric/display coordinates."""
import math
import re
import numpy as np
from .axis_image import runs, ocr


def first(obj, names, default=None):
    return next((obj[n] for n in names if n in obj and obj[n] is not None), default)


def number(v):
    if isinstance(v, (int,float)):
        return float(v)
    s=str(v).strip().replace('−','-').replace('–','-').replace('{','').replace('}','').replace('$','')
    superscript=str.maketrans('⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹','-+0123456789')
    s=re.sub(r'10([⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+)',lambda m:'10^'+m[1].translate(superscript),s)
    m=re.fullmatch(r'(?:(\d+(?:\.\d+)?)\s*[×x*]\s*)?10\s*\^\s*([+-]?\d+)',s)
    if m:
        return float(m[1] or 1)*10**int(m[2])
    return float(s.rstrip('%').strip())


def tick_marks(rec, axis):
    """Look for short connected marks projecting from the inked spine or panel edge."""
    a=rec.dark if axis=='x' else rec.dark.T
    start,end=(rec.x0,rec.x1) if axis=='x' else (rec.y0,rec.y1)
    cross=rec.y1 if axis=='x' else rec.x0
    outward=1 if axis=='x' else -1
    profiles=[]
    for direction in (outward,-outward):
        width=a.shape[1]
        lengths=np.zeros(width,dtype=int)
        candidates=np.arange(max(0,start-2), min(width,end+3))
        for p in candidates:
            # A spine can lie one or two pixels beside the inferred interior rectangle.
            sample=[a[i,p] for j in range(2,27) if 0 <= (i:=cross+direction*j)<a.shape[0]]
            if not sample:continue
            ink=np.flatnonzero(sample)
            if not len(ink) or ink[0]>3:continue
            stop=next((j for j in range(ink[0],len(sample)) if not sample[j]),len(sample))
            if stop<len(sample):
                lengths[p]=stop-ink[0]
        profile=[((a+b)/2,int(lengths[a:b+1].max())) for a,b in runs(lengths>=2) if b-a<=5]
        if len(profile)>=2:profiles.append(profile)
    # Pale grid lines may be the only y tick marks. Their connected projected
    # coverage distinguishes them from numbers, legends and the colored data.
    neutral=(rec.val < .975) & (rec.chroma < .09)
    grid=neutral[rec.y0:rec.y1+1,rec.x0:rec.x1+1]
    projection=grid.mean(axis=1 if axis=='y' else 0)
    interior=rec.y0 if axis=='y' else rec.x0
    rules=[(interior+(a+b)/2,4) for a,b in runs(projection>=.65) if b-a<=4]
    if len(rules)>=2:profiles.append(rules)
    return profiles


def match_positions(rec, axis, values, log, reversed_axis, given):
    ordered=sorted(set(values),reverse=(axis=='y') != reversed_axis)
    if len(ordered)<2:return None
    t=np.asarray(ordered,dtype=float)
    if log:
        if min(t)<=0:raise ValueError(f'{axis} log ticks must be positive')
        t=np.log10(t)
    span=(t-t[0])/(t[-1]-t[0])
    solutions={}
    for marks in tick_marks(rec,axis):
        if len(marks)>150:continue
        pos=np.array([p for p,n in marks]); lengths=np.array([n for p,n in marks])
        # Try regular major ticks first; minor ticks can have a different length.
        for cut in sorted(set([2,max(2,round(.7*max(lengths)))]),reverse=True):
            pts=pos[lengths>=cut]; strength=lengths[lengths>=cut]
            if len(pts)<len(t):continue
            for i in range(len(pts)-len(t)+1):
                for j in range(i+len(t)-1,len(pts)):
                    pred=pts[i]+span*(pts[j]-pts[i])
                    ids=np.abs(pts[:,None]-pred).argmin(axis=0)
                    err=float(np.max(np.abs(pts[ids]-pred)))
                    if err>2 or len(set(ids))!=len(t):continue
                    anchors=tuple(float(p) for p in pts[ids])
                    if given and any(abs(anchors[ordered.index(v)]-p)>2 for p,v in given):
                        continue
                    # Prefer candidates explaining more of the equally long source ticks.
                    quality=(len(t)/len(pts), round(float(np.mean(strength[ids])/max(lengths)),2), -round(err,1))
                    solutions[anchors]=max(solutions.get(anchors,(-1,0,0)),quality)
    if not solutions:return None
    ranks=sorted(solutions,key=solutions.get,reverse=True)
    if len(ranks)>1 and solutions[ranks[0]]==solutions[ranks[1]] and max(abs(a-b) for a,b in zip(ranks[0],ranks[1]))>2:
        return None
    return list(zip(ranks[0],ordered))


def printed_anchors(rec, name, allowed):
    """Use printed numeric glyphs as an independent witness to axis direction."""
    if len(set(allowed))<2:return []
    if name=='y':
        a=max(0,rec.x0-min(150,rec.x0));b=max(1,rec.x0-3)
        top=max(0,rec.y0-15);area=(a,top,b,min(rec.H,rec.y1+16))
    else:
        a=max(0,rec.x0-22);top=min(rec.H-1,rec.y1+3)
        area=(a,top,min(rec.W,rec.x1+23),min(rec.H,rec.y1+40))
    groups={}
    for word in ocr(rec.im.crop(area),psm=11,scale=2):
        if word['conf']<45:continue
        try:num=number(word['text'])
        except (TypeError,ValueError,OverflowError):continue
        match=next((v for v in allowed if math.isclose(v,num,rel_tol=1e-8,abs_tol=1e-15)),None)
        if match is None:continue
        coord=top+(word['y0']+word['y1'])/2 if name=='y' else a+(word['x0']+word['x1'])/2
        groups.setdefault(match,[]).append(coord)
    # Snap each label center to an independently measured mark within the glyph height.
    marks={p for group in tick_marks(rec,name) for p,length in group}
    pairs=[]
    for val,centers in groups.items():
        if len(centers)!=1 or not marks:continue
        pos=min(marks,key=lambda p:abs(p-centers[0]))
        if abs(pos-centers[0])<=5.5:pairs.append((float(pos),float(val)))
    return sorted(pairs)


def axis_metadata(meta,name):
    axes=meta.get('axes') or {}
    raw=first(meta,[name+'_axis',name],axes.get(name,{}) if isinstance(axes,dict) else {})
    raw=dict(raw) if isinstance(raw,dict) else {}
    for k in ('label','scale','ticks','range','min','max','direction','unit','units'):
        if name+'_'+k in meta:raw.setdefault(k,meta[name+'_'+k])
    for suffix,k in [('lim','range'),('scale','scale'),('label','label')]:
        if name+suffix in meta:raw.setdefault(k,meta[name+suffix])
    return raw


class Scale:
    def __init__(self,raw,name,rec):
        scale=str(first(raw,['scale','type'],'linear')).lower()
        self.logarithmic=scale in ('log','log10','logarithmic')
        self.label=str(first(raw,['label','title','name'],name))
        unit=first(raw,['unit','units'])
        if isinstance(unit,str) and unit.strip() and unit.strip() not in self.label:
            self.label+=f' ({unit.strip()})'
        bounds=(rec.x0,rec.x1) if name=='x' else (rec.y1,rec.y0)
        rev=bool(raw.get('inverted') is True) or raw.get('direction') in ('descending','decreasing','reversed')
        if rev:bounds=bounds[::-1]
        values=[];pairs=[];display={}
        ticks=raw.get('ticks',[])
        if isinstance(ticks,dict):
            if 'values' in ticks:
                vals=ticks['values']
                pix=first(ticks,['pixels','positions'],[None]*len(vals))
                labels=ticks.get('labels',[None]*len(vals))
                if len(vals)!=len(pix) or len(vals)!=len(labels):raise ValueError('Unpaired tick metadata')
                ticks=[{'value':v,'pixel':p,'label':label} for v,p,label in zip(vals,pix,labels)]
            else:ticks=[dict(pixel=p,value=v) for p,v in ticks.items()]
        for tick in ticks:
            px=None
            if isinstance(tick,dict):
                v=first(tick,['value','val','label'])
                px=first(tick,['pixel','px','pos','position',name+'_px','pixel_'+name])
                if isinstance(px,(tuple,list)):px=px[int(name=='y')]
                txt=tick.get('label')
            elif isinstance(tick,(list,tuple)):
                px,v=tick;txt=None
            else:v=tick;txt=None
            val=number(v)
            values.append(val)
            display[val]=str(txt) if txt is not None else str(v) if isinstance(v,str) else f'{val:.12g}'
            if px is not None:pairs.append((float(px),val))
        limits=first(raw,['range','limits','domain'])
        if isinstance(limits,dict):limits=[limits['min'],limits['max']]
        if limits is None and 'min' in raw and 'max' in raw:limits=[raw['min'],raw['max']]
        self.method='given pixel anchors'
        if len(pairs)<2 and limits is not None:
            pairs=list(zip(bounds,map(number,limits)));self.method='source range and plot bounds'
        if len(pairs)<2 and any(s in scale for s in ('fraction','relative','normalized','proportion','percent')):
            pairs=list(zip(bounds,(0,100 if 'percent' in scale else 1)));self.method='fraction of frame height'
        if len(pairs)<2 and values:
            matched=match_positions(rec,name,values,self.logarithmic,rev,pairs)
            if matched:
                pairs=matched;self.method='source tick marks paired to supplied values'
        if len(pairs)<2:
            rec.ov[name+'scale']='log' if self.logarithmic else 'linear'
            cal=rec.calibrate(name)
            if cal is None:raise ValueError(f'Cannot locate two reliable labeled ticks on {name}; provide original-scale pixel/value anchors.')
            pairs=cal['pairs'];self.method=cal['method']
            if values:
                pairs=[(p,v) for p,v in pairs if any(math.isclose(v,u,rel_tol=1e-8,abs_tol=1e-12) for u in values)]
                if len(pairs)<2:raise ValueError(f'OCR disagrees with supplied {name} labels; locate two tick centers.')
        self.printed=[]
        if self.logarithmic or rev:
            self.printed=printed_anchors(rec,name,values or [v for _,v in pairs])
        self.orientation="metadata or conventional axis direction"
        if len(self.printed)>=2 and len({p for p,_ in self.printed})>=2:
            inkpx,inkv=np.asarray(self.printed).T
            encoded=np.log10(inkv) if self.logarithmic else inkv
            km,kb=np.polyfit(inkpx,encoded,1)
            spans=abs(bounds[1]-bounds[0])
            residual=max(abs(inkpx-(encoded-kb)/km)) if km else math.inf
            if np.ptp(inkpx)>=.35*spans and residual<=3:
                oldpx,oldv=np.asarray(pairs).T
                oldm,oldb=np.polyfit(oldpx,np.log10(oldv) if self.logarithmic else oldv,1)
                self.orientation="confirmed by printed tick labels"
                if oldm==0 or max(abs(inkpx-(encoded-oldb)/oldm))>max(4,.015*spans):
                    pairs=self.printed
                    self.method="printed labels matched to tick marks"
                    self.orientation="earlier mapping conflicts with printed tick labels; used source orientation"
        px,v=np.array(pairs,dtype=float).T
        if not np.isfinite(px).all() or not np.isfinite(v).all() or len(np.unique(px))<2:raise ValueError('Invalid axis anchors')
        if self.logarithmic and min(v)<=0:raise ValueError('Nonpositive logarithmic axis')
        tv=np.log10(v) if self.logarithmic else v
        self.m,self.b=np.polyfit(px,tv,1)
        if abs(self.m)<1e-15:raise ValueError('Axis is constant')
        self.error=float(np.max(abs(px-(tv-self.b)/self.m)))
        if self.error>3:raise ValueError(f'Non-affine {name} anchors: {self.error:.1f} pixel residual.')
        self.anchors=[[float(p),float(w)] for p,w in pairs]
        self.ticks=list(dict.fromkeys(values or v.tolist()))
        if self.logarithmic and not values:
            ends=sorted(self.value(p) for p in bounds)
            decades=[10.**e for e in range(math.ceil(math.log10(ends[0])-1e-9),math.floor(math.log10(ends[1])+1e-9)+1)]
            self.ticks=sorted(set(self.ticks+decades))
        self.display={val:display.get(val,f'{val:.12g}') for val in self.ticks}

    def value(self,p):
        k=float(self.m*p+self.b)
        return 10**k if self.logarithmic else k

    def pixel(self,val):
        return float(((math.log10(val) if self.logarithmic else val)-self.b)/self.m)
