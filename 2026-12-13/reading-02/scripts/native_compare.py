"""Read a trace from source pixels and compare it with separately supplied source-table rows."""
import argparse,csv,json,math,re
from pathlib import Path
import numpy as np
from figlib import load_image
from native_tables import read_delimited
from interval_trends import trace_groups

# factor to the named reference unit, offset to apply after scaling
UNITS = {}
for dim,base in [('pressure','Pa'),('capacitance','F'),('voltage','V'),('frequency','Hz'),('length','m'),('time','s'),('current','A'),('force','N'),('mass','g')]:
    for prefix,factor in [('',1),('p',1e-12),('n',1e-9),('u',1e-6),('m',1e-3),('c',1e-2),('k',1e3),('M',1e6)]:
        UNITS[prefix+base]=(dim,factor,0.)
UNITS.update({'mmHg':('pressure',133.322387415,0.),'Torr':('pressure',101325/760,0.),'degC':('temp',1.,273.15),'K':('temp',1.,0.),'min':('time',60.,0.),'h':('time',3600.,0.)})

def convert(value,src,dst):
    def key(s):return s.strip().replace('μ','u').replace('µ','u').replace('°C','degC').replace(' ','')
    a,b=key(src),key(dst)
    if a==b and a:return value
    if a not in UNITS or b not in UNITS or UNITS[a][0]!=UNITS[b][0]:
        raise ValueError(f'Unsupported conversion: {src} to {dst}')
    _,ka,oa=UNITS[a];_,kb,ob=UNITS[b]
    return (value*ka+oa-ob)/kb

def calibration(axis):
    pairs=np.array(axis['ticks'],dtype=float)
    if pairs.ndim!=2 or pairs.shape[1]!=2 or len(np.unique(pairs[:,0]))<2: raise ValueError('Need two distinct tick pixels')
    xp,yp=pairs.T
    if axis['scale']=='log10':yp=np.log10(yp)
    elif axis['scale']!='linear':raise ValueError('Supply linear or log10')
    a,b=np.polyfit(xp,yp,1)
    if not np.isfinite([a,b]).all() or a==0:raise ValueError('Invalid calibration')
    residual=float(max(abs((yp-b)/a-xp)))
    trans=lambda v: 10**v if axis['scale']=='log10' else v
    inv=lambda v: math.log10(v) if axis['scale']=='log10' else v
    return (lambda p:float(trans(a*p+b))), (lambda v:float((inv(v)-b)/a)),residual

def color(v):
    if isinstance(v,str):
        v=v.strip().lstrip('#');return np.array([int(v[i:i+2],16) for i in (0,2,4)])
    return np.array(v,dtype=float)

def extract(plan,root):
    img=load_image(str(root/plan['figure']))[0].astype(float);header,rows,lines=read_delimited(root/plan['table'])
    col=plan['columns']; js={k:header.index(col[k]) for k in ('x','y')}
    if col.get('series'):js['series']=header.index(col['series'])
    xt,xtoinv,xres=calibration(plan['x']);yt,_,yres=calibration(plan['y'])
    left,top,right,bottom=plan['plot_bounds']; samples=[]
    for record,line in zip(rows,lines):
        label=record[js['series']] if 'series' in js else next(iter(plan['colours']))
        row={'series':label,'row':line,'table_locator':f"{plan['table']}:line {line}, column {col['y']}",'source_text':record[js['y']],'source_unit':plan['table_y_unit'],'figure_unit':plan['y']['unit'],'figure_locator':None,'comparison':'unreadable'}
        samples.append(row)
        try:
            value=float(record[js['y']]);x=convert(float(record[js['x']]),plan['table_x_unit'],plan['x']['unit'])
            standard=convert(value,plan['table_y_unit'],plan['y']['unit']);p=int(round(xtoinv(x)))
            row.update(x=x,source_value=value,source_in_figure_unit=standard)
            if not left<=p<=right:raise ValueError('Outside calibrated x range')
            if label not in plan['colours']:raise ValueError('Series ink not assigned from the legend')
            bins=[]
            for px in range(max(left,p-1),min(right,p+1)+1):
                ink=np.linalg.norm(img[top:bottom+1,px]-color(plan['colours'][label]),axis=1)<=plan.get('tolerance_rgb',18)
                for lx,ty,rx,by in plan.get('exclude',[]):
                    if lx<=px<=rx:ink[max(0,ty-top):max(0,by-top+1)]=False
                bins.extend((np.flatnonzero(ink)+top).tolist())
            bins=np.unique(bins)
            if not len(bins):raise ValueError('No matching source ink at this x')
            if np.any(np.diff(bins)>3):raise ValueError('Multiple disjoint ink runs at this x; identify legends, crossings or error bars')
            py=(float(bins[0])+float(bins[-1]))/2
            # Include the measured stroke half-width, calibration residual and one raster-pixel tolerance.
            dy=max(1.,(float(bins[-1])-float(bins[0])+1)/2)+yres+1.
            y=yt(py);low,high=sorted([yt(py-dy),yt(py+dy)])
            row.update(figure_value=y,reading_interval=[low,high],figure_locator={'file':plan['figure'],'panel':plan.get('panel'),'x_px':p,'y_px':py},comparison='agree' if low<=standard<=high else 'conflict')
        except (ValueError,KeyError,OverflowError) as ex:
            row['reason']=str(ex)
    for r in samples:
        if "reading_interval" in r:
            r["reading_error"] = max(abs(v-r["figure_value"]) for v in r["reading_interval"])
    trends = trace_groups(samples,"series","x","figure_value","reading_error","figure_locator","segment",plan["x"]["scale"]=="log10")
    return {'interval_trends':trends,'ticks_x':plan['x'],'ticks_y':plan['y'],'calibration_residual_px':{'x':xres,'y':yres},'readings':samples}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('plan',type=Path);p.add_argument('input',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    data=extract(json.loads(a.plan.read_text()),a.input)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
    print(' '.join(f"{name}={sum(r['comparison']==name for r in data['readings'])}" for name in ('agree','conflict','unreadable')))
