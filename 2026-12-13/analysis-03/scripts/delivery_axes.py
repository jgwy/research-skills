"""Protect scientific-axis extents and inspect glyphs in the exported vector PDF."""
import math
import os
from pathlib import Path


def _rgb(value):
    from matplotlib.colors import to_rgba
    try:
        color=to_rgba(value)
        return tuple(float(v) for v in color[:3]) if color[3]>0 else None
    except (TypeError,ValueError):
        return None


def _rows(values):
    for x,y in values:
        try:
            x,y=float(x),float(y)
        except (TypeError,ValueError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            yield x,y


def _artist_data(ax):
    from matplotlib.collections import PathCollection,LineCollection
    points, markers = [],[]
    for line in ax.lines:
        if not line.get_visible() or line.get_transform()!=ax.transData:
            continue
        xy=list(_rows(line.get_xydata()));points.extend(xy)
        mark=line.get_marker()
        if mark in (None,'None','none','',' ','_','|') or not line.get_markersize():
            continue
        color=_rgb(line.get_markerfacecolor()) or _rgb(line.get_markeredgecolor()) or _rgb(line.get_color())
        if color:
            markers.extend((x,y,color,float(line.get_markersize())) for x,y in xy)
    for coll in ax.collections:
        if not coll.get_visible(): continue
        if isinstance(coll,PathCollection) and coll.get_offset_transform()==ax.transData:
            offsets=list(_rows(coll.get_offsets()));points.extend(offsets)
            colors=coll.get_facecolors()
            if len(colors)==0: colors=coll.get_edgecolors()
            sizes=coll.get_sizes()
            for n,(x,y) in enumerate(offsets):
                color=_rgb(colors[n%len(colors)]) if len(colors) else None
                if color and len(sizes):
                    markers.append((x,y,color,math.sqrt(max(0,float(sizes[n%len(sizes)])))))
        elif isinstance(coll,LineCollection) and coll.get_transform()==ax.transData:
            for segment in coll.get_segments():points.extend(_rows(segment))
    # Blended transforms (axis spines, reference lines and text) are deliberately excluded.
    return points,markers


def _repair_one(get_bounds,set_bounds,scale,values,locked):
    low,high=map(float,get_bounds())
    if locked or scale not in ('log','linear'):
        return False
    xs=[v for v in values if math.isfinite(v) and (scale!='log' or v>0)]
    if not xs:return False
    rev=low>high
    lo,hi=sorted((low,high)); vmin,vmax=min(xs),max(xs)
    if vmin>=lo and vmax<=hi:return False
    log=scale=='log'
    unit=math.log if log else lambda x:x
    axis=math.exp if log else lambda x:x
    low_t=min(unit(lo),unit(vmin));high_t=max(unit(hi),unit(vmax))
    margin=max((high_t-low_t)*0.025,1e-8)
    if vmin<lo:lo=axis(low_t-margin)
    if vmax>hi:hi=axis(high_t+margin)
    set_bounds((hi,lo) if rev else (lo,hi))
    return True


def _redraw(fig,files):
    from PIL import Image
    for file in files:
        path=Path(file);ext=path.suffix.lower()
        if ext not in ('.png','.pdf','.svg','.tif','.tiff','.jpg','.jpeg'):continue
        options={}
        if ext in ('.png','.tif','.tiff','.jpg','.jpeg'):
            with Image.open(path) as im:
                dp=im.info.get('dpi')
                options['dpi']=float(dp[0]) if dp else im.width/fig.get_size_inches()[0]
                if 'A' in im.getbands() and im.getchannel('A').getextrema()[0]==0:
                    options['transparent']=True
        temp=path.with_name(path.stem+'.axis-adjusted'+path.suffix)
        fig.savefig(temp,**options)
        os.replace(temp,path)


def _pdf_receipt(fig,ax,markers,files):
    pdf=next((str(f) for f in files if str(f).lower().endswith('.pdf')),None)
    if not pdf:return {'status':'no PDF in requested exports'}
    try:
        import fitz
    except ImportError:
        return {'status':'PDF vector inspection unavailable'}
    from collections import defaultdict
    with fitz.open(pdf) as doc:
        if len(doc)!=1:return {'status':'expected one figure per PDF'}
        page=doc[0]; w,h=map(float,fig.get_size_inches()); pw,ph=page.rect.width,page.rect.height
        if abs(w*72-pw)>1 or abs(h*72-ph)>1:return {'status':'PDF crop differs from the figure canvas; check visually'}
        screen=fig.bbox
        def pt(x,y):return (x/screen.width*pw,ph-y/screen.height*ph)
        # Index small vector glyphs in the exported page. Verify color and center for each requested marker.
        glyphs=defaultdict(list)
        for v in page.get_drawings():
            box=v['rect'];colors=[tuple(c) for c in (v.get('fill'),v.get('color')) if c and len(c)==3]
            if not colors or not (0.15<box.width<80 and 0.15<box.height<80):continue
            x,y=(box.x0+box.x1)/2,(box.y0+box.y1)/2
            glyphs[int(x//8),int(y//8)].append((x,y,box.width,box.height,colors))
        missing=[];visible=0
        bbox=ax.bbox
        for x,y,color,size in markers:
            sx,sy=ax.transData.transform((x,y))
            if not bbox.contains(sx,sy):continue
            visible+=1;px,py=pt(sx,sy);gx,gy=int(px//8),int(py//8)
            found=False
            for ix in (gx-1,gx,gx+1):
                for iy in (gy-1,gy,gy+1):
                    for cx,cy,gw,gh,colors in glyphs[ix,iy]:
                        if max(abs(px-cx),abs(py-cy))<=max(1.1,size*.16) and max(gw,gh)<=max(size*2+1,2) and any(max(abs(a-b) for a,b in zip(color,c))<=.04 for c in colors):
                            found=True;break
                    if found:break
                if found:break
            if not found:missing.append([x,y])
        words=page.get_text('words')
        from matplotlib.ticker import FixedLocator
        ticks={}
        for label,axis in [('x',ax.xaxis),('y',ax.yaxis)]:
            if not isinstance(axis.get_major_locator(),FixedLocator):continue
            checked=[]
            for tick in axis.get_major_ticks():
                for artist in (tick.label1,tick.label2):
                    t=artist.get_text()
                    if not t or not artist.get_visible():continue
                    # Plain numeric labels can be read reliably from point-sized word boxes.
                    try:float(t.replace('−','-').replace(',',''))
                    except ValueError:continue
                    tpos=artist.get_transform().transform(artist.get_position())
                    coord=pt(*tpos)[0 if label=='x' else 1]
                    ok=any(a[4].replace('−','-')==t.replace('−','-') and
                           abs(((a[0]+a[2])/2 if label=='x' else (a[1]+a[3])/2)-coord)<=max(4,artist.get_fontsize()) for a in words)
                    checked.append({'label':t,'located_near_tick':ok})
            ticks[label]=checked
        return {'status':'inspected rendered PDF','file':Path(pdf).name,'expected_visible_marker_centres':visible,
                'matching_colour_vector_glyphs':visible-len(missing),'unconfirmed_centres':missing[:24],
                'numeric_fixed_labels':ticks,'scope':'Marker center and color from the PDF. Coincident markers may share a glyph; rasterized layers need visual inspection.'}


def inspect_and_repair(fig,files,preserve_crop=False,required_ticks=None):
    """Re-export when a declared tick or a finite data observation was clipped. preserve_crop may be True or axes."""
    from matplotlib.ticker import FixedLocator
    fig.canvas.draw();panels=[];changed=False
    for i,ax in enumerate(fig.axes):
        if not ax.get_visible() or getattr(ax,'name','')!='rectilinear' or getattr(ax,'_colorbar',None) is not None: continue
        points,markers=_artist_data(ax)
        if not points:continue
        before=[list(ax.get_xlim()),list(ax.get_ylim())];ticks={}
        declared=(required_ticks or {}).get(i,{})
        for label,axis,set_ticks,set_labels in (('x',ax.xaxis,ax.set_xticks,ax.set_xticklabels),('y',ax.yaxis,ax.set_yticks,ax.set_yticklabels)):
            if label not in declared:continue
            values=[float(v) for v in declared[label]]
            scale=ax.get_xscale() if label=='x' else ax.get_yscale()
            if not values or any(not math.isfinite(v) or (scale=='log' and v<=0) for v in values):
                raise ValueError("Required ticks must be finite and inside the axis transform domain")
            labels=declared.get(label+"labels",["%g"%v for v in values])
            if len(labels)!=len(values):raise ValueError("Tick labels and positions must have equal lengths")
            current=axis.get_major_locator()
            if not isinstance(current,FixedLocator) or list(current.locs)!=values or [x.get_text() for x in axis.get_ticklabels()]!=list(labels):
                set_ticks(values);set_labels(labels)
                # set_ticks itself expands a view to the last tick without a marker margin.
                # Restore the original intended view and let the union repair below handle spacing.
                (ax.set_xlim if label=="x" else ax.set_ylim)(before[0 if label=="x" else 1])
                changed=True

        if isinstance(preserve_crop,bool):locked=preserve_crop
        else:locked=ax in preserve_crop
        for n,(letter,axis,scale,getter,setter) in enumerate((('x',ax.xaxis,ax.get_xscale(),ax.get_xlim,ax.set_xlim),('y',ax.yaxis,ax.get_yscale(),ax.get_ylim,ax.set_ylim))):
            fixed=list(axis.get_major_locator().locs) if isinstance(axis.get_major_locator(),FixedLocator) else []
            ticks[letter]=list(map(float,fixed))
            values=[p[n] for p in points]+fixed
            changed|=_repair_one(getter,setter,scale,values,locked)
        panels.append((ax,markers,{'panel':i+1,'bounds_before':before,'fixed_ticks':ticks,'intentional_crop':locked}))
    if changed: _redraw(fig,files)
    fig.canvas.draw()
    output=[]
    for ax,markers,entry in panels:
        entry['bounds_after']=[list(ax.get_xlim()),list(ax.get_ylim())]
        entry['artist_marker_centres']=len(markers)
        entry['centres_inside_axes']=sum(bool(ax.bbox.contains(*ax.transData.transform((x,y)))) for x,y,_,_ in markers)
        entry['pdf']=_pdf_receipt(fig,ax,markers,files)
        output.append(entry)
    return {'rewrote_exports':changed,'panels':output}
