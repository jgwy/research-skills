"""Classify unobserved line intervals using visible ink, bounding patches and source annotations."""
import re
import numpy as np


def patch_support(im,x0,x1,ya,yb):
    """Find an independently visible, differently filled band near the two ends of a trace."""
    h,w=im.shape[:2]
    if x1-x0<5:return 0.
    xa,xb=max(0,x0+1),min(w,x1)
    left=max(0,x0-8);right=min(w,x1+9)
    if xa>=xb or left==x0 or right<=x1+1:return 0.
    half=max(7,min(23,int(h*.06)))
    lo=max(0,int(min(ya,yb))-half)
    hi=min(h,int(max(ya,yb))+half+1)
    middle=im[lo:hi,xa:xb]
    borders=np.concatenate((im[lo:hi,left:x0],im[lo:hi,x1+1:right]),axis=1)
    if not middle.size or not borders.size:return 0.
    row_fill=np.median(middle,axis=1)
    outside=np.median(borders,axis=1)
    flat=(np.max(abs(middle-row_fill[:,None,:]),axis=2)<9).mean(axis=1)
    contrast=(np.linalg.norm(row_fill-outside,axis=1)>13)
    return float(np.mean((flat>.60)&contrast))


def covers_rect(rects,x0,x1,y0,y1,left,top):
    for rect in rects:
        if not isinstance(rect,(list,tuple)) or len(rect)!=4:continue
        l,t,r,b=rect
        if (min(x1+left,r)-max(x0+left,l)+1)>=.7*(x1-x0+1) and t<=((y0+y1)/2+top)<=b:return True
    return False


def classify(layers,raster,left,top,sx,source_note,rects):
    h,w=raster.shape[:2]
    result=[];z=[];bridges=[]
    note=str(source_note or '')
    explicit_interruption=bool(re.search(r'acquisit\w* interrupt|record\w* (?:gap|break|interrupt)|dropout|data gap|missing interval|missing data|interrupt\w* (?:in|of|during).*record|采集.{0,7}中断|缺测',note,re.I))
    if re.search(r'(?:no|without)\s+(?:acquisition\s+|recording\s+)?interrupt|无采集中断|没有缺测',note,re.I):
        explicit_interruption=False
    for i,layer in enumerate(layers):
        if layer['sticks']:continue
        pieces=layer['pieces']
        for previous,subsequent in zip(pieces,pieces[1:]):
            xprev,yprev=previous[-1];xnext,ynext=subsequent[0]
            a,b=xprev+1,xnext-1
            if b<a:continue
            xx=np.arange(a,b+1,dtype=int)
            ys=np.rint(np.interp(xx,[xprev,xnext],[yprev,ynext])).astype(int)
            scope={'series':layer['name'],'source_columns':[int(a+left),int(b+left)],
                   'x_interval':[round(sx.value(a+left),7),round(sx.value(b+left),7)],
                   'width_pixels':int(b-a+1)}
            if covers_rect(rects,a,b,yprev,ynext,left,top):
                kind='declared mask'
            else:
                best=(0.,None)
                if len(xx)<=max(12,min(30,.04*w)):
                    for j,other in enumerate(layers):
                        if i==j or other['rgb']==layer['rgb']:continue
                        colored=np.zeros(len(xx),bool)
                        for dy in range(-2,3):
                            pix=raster[np.clip(ys+dy,0,h-1),xx,:]
                            colored|=(np.linalg.norm(pix-np.array(other['rgb']),axis=1)<48)
                        strength=float(colored.mean())
                        if strength>best[0]:best=(strength,j)
                if best[0]>=.65:
                    j=best[1];kind='foreground series occlusion'
                    scope['foreground_series']=layers[j]['name']
                    z.append((i,j))
                    bridges.append((i,j,xprev,yprev,xnext,ynext))
                elif patch_support(raster,a,b,yprev,ynext)>=.55:
                    kind='visible overlay patch'
                else:
                    kind='uncovered interruption' if len(xx)>=max(6,.012*w) else 'unresolved short gap'
            scope['kind']=kind;result.append(scope)
    uncovered=[x for x in result if x['kind']=='uncovered interruption']
    # Upgrade an isolated visible break to a source-attributed interruption only
    # when the supplied metadata confirms such an event. Preserve the original wording.
    if explicit_interruption and len(uncovered)==1:
        uncovered[0]['kind']='acquisition interruption reported by source'
    return result,z,bridges


def summarize(records,source_note,has_sticks):
    grouped={}
    for r in records:
        grouped.setdefault((r['series'],r['kind']),[]).append(r['x_interval'])
    parts=[]
    for (name,typ),intervals in grouped.items():
        vals=', '.join(f'{a:g} to {b:g}' for a,b in intervals[:4])
        if len(intervals)>4:vals+=f' and {len(intervals)-4} further intervals (see evidence)'
        parts.append(f'{name}: {typ} at x={vals}.')
    if not parts:parts.append('No interior missing interval was detected in the visible line traces.')
    parts.append('Missing spans contain no reconstructed CSV observations.')
    if has_sticks:parts.append('Vertical sticks contribute one visible tip each; an entirely hidden stick cannot be counted.')
    if source_note:parts.append('Source note: '+str(source_note))
    return ' '.join(parts)
