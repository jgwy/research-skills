"""Reconcile a native chart scale with replacement measurements and inspect the saved plot."""
from math import ceil, floor, isfinite, log10

from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Pt
from scatter_export import grid_bounds


def category_range(chart):
    """Limits for ordinary category plots, including positive and negative stack totals."""
    if len(chart.plots)!=1 or len(chart._chartSpace.xpath('./c:chart/c:plotArea/c:valAx'))!=1:
        return
    plot=chart.plots[0]._element
    typ=plot.tag.rsplit('}',1)[-1]
    if typ not in ('barChart','lineChart','areaChart') or chart._chartSpace.xpath('.//c:valAx/c:scaling/c:logBase'):
        return
    mode=plot.xpath('./c:grouping/@val')
    if mode==['percentStacked']:
        return
    rows=[list(s.values) for s in chart.series]
    if mode==['stacked']:
        sums=[]
        for entries in zip(*rows):
            sums.extend([sum(x for x in entries if x is not None and x<0),
                         sum(x for x in entries if x is not None and x>0)])
        values=sums
    else:
        values=[x for series in rows for x in series if x is not None]
    if not values:
        return
    return min(values),max(values),typ=='barChart'


def axis_state(chart):
    if len(chart._chartSpace.xpath('./c:chart/c:plotArea/c:valAx'))!=1:
        return
    axis=chart.value_axis
    return dict(title=axis.axis_title.text_frame.text if axis.has_title else '',
                minimum=axis.minimum_scale, maximum=axis.maximum_scale,
                step=axis.major_unit, format=axis.tick_labels.number_format)


def nice_step(width):
    if width<=0:
        return 1.0
    unit=10**floor(log10(width/5))
    return next(n*unit for n in (1,2,2.5,5,10) if n*unit>=width/5-1e-10*unit)


def tick_format(step):
    if step<1e-6 or step>=1e7:
        return '0.##E+00'
    digits=len(f'{step:.8f}'.rstrip('0').split('.')[-1])
    return '0'+('.'+'0'*digits if digits else '')


def align_axis(chart,spec):
    """Keep compatible manual settings. Replace bounds that would hide updated values."""
    extent=category_range(chart)
    options=spec.get('axis') or {}
    if not extent:
        if options:
            raise ValueError('Manual axis settings require a single linear category plot in measured units.')
        return None
    left,right,bars=extent
    axis=chart.value_axis
    previous=axis_state(chart)
    low,high,step=previous['minimum'],previous['maximum'],previous['step']
    policy=options.get('mode','auto')
    if policy not in ('auto','keep','fit'):
        raise ValueError('Axis mode must be auto, fit or keep.')
    include_zero=options.get('zero',bars)
    bottom=min(left,0) if include_zero else left
    top=max(right,0) if include_zero else right
    clipped=(low is not None and left<low) or (high is not None and right>high)
    compressed=(high is not None and low is not None and 0<top-bottom<(high-low)/20)
    span=(high if high is not None else top)-(low if low is not None else bottom)
    stale_step=step and span>0 and (span/step>25 or span/step<1)
    if clipped and policy=='keep':
        raise ValueError('The locked value axis clips measurements. Resolve the requested bounds before export.')
    reason='retained'
    if policy=='fit' or clipped or ((compressed or stale_step) and policy!='keep') or options.get('zero'):
        reason='requested' if policy=='fit' or options.get('zero') else ('clipping' if clipped else 'compressed' if compressed else 'tick spacing')
        step=nice_step(top-bottom if top>bottom else abs(top))
        low=step*floor(bottom/step+1e-10)
        high=step*ceil(top/step-1e-10)
        if high<=low:
            low,high=low-step,high+step
        low,high=float(f'{low:.13g}'),float(f'{high:.13g}')
    if 'min' in options or 'max' in options:
        low=float(options.get('min',low if low is not None else bottom))
        high=float(options.get('max',high if high is not None else top))
        step=nice_step(high-low)
        reason='requested'
    if 'step' in options:
        step=float(options['step'])
        reason='requested'
    if not all(isfinite(v) for v in (low,high,step) if v is not None) or (step is not None and step<=0):
        raise ValueError('Provide finite bounds and a positive tick step.')
    if (low is not None and left<low-1e-11) or (high is not None and right>high+1e-11):
        raise ValueError(f'Axis limits would truncate the observed range {left:g} to {right:g}.')
    if low is not None and high is not None and low>=high:
        raise ValueError('The top of the value scale must exceed the bottom.')
    if reason!='retained':
        axis.minimum_scale=low
        axis.maximum_scale=high
        axis.major_unit=step
        axis.minor_unit=None
        axis.tick_labels.number_format=tick_format(step)
        axis.tick_labels.number_format_is_linked=False
    if options.get('format'):
        axis.tick_labels.number_format=options['format']
        axis.tick_labels.number_format_is_linked=False
    negative_fill_policy=[]
    if bars and left<0 and policy!='keep' and chart.chart_type==XL_CHART_TYPE.COLUMN_CLUSTERED:
        # The default inversion flag is ambiguous across renderers. An explicit
        # template choice or a custom negative fill has priority.
        for series in chart.series:
            if not any(v is not None and v<0 for v in series.values):continue
            if series._element.xpath('./c:invertIfNegative | .//*[local-name()="invertSolidFillFmt"]'):continue
            series.invert_if_negative=False
            negative_fill_policy.append(series.name)
    if bars and left<0<right and policy!='keep' and chart.chart_type==XL_CHART_TYPE.COLUMN_CLUSTERED:
        from pptx.enum.chart import XL_TICK_LABEL_POSITION
        if options.get('labels_below',True):
            chart.category_axis.tick_label_position=XL_TICK_LABEL_POSITION.LOW
    if spec.get('data_format'):
        plot=chart.plots[0]
        add=not plot.has_data_labels
        plot.has_data_labels=True
        if add: plot.data_labels.font.size=Pt(12)
        plot.data_labels.number_format=spec['data_format']
        plot.data_labels.number_format_is_linked=False
    return dict(before=previous,after=axis_state(chart),data_limits=[left,right],decision=reason,explicit_negative_fill=negative_fill_policy)


def check_columns(chart,page,box,drawings):
    """Read signed column heights within each category slot and verify their zero line."""
    axis=chart.value_axis
    lo,hi=axis.minimum_scale,axis.maximum_scale
    if lo is None or hi is None or not lo<=0<=hi or lo==hi or chart.chart_type!=XL_CHART_TYPE.COLUMN_CLUSTERED:return
    if chart._chartSpace.xpath('.//c:scaling/c:orientation[@val="maxMin"]'):return
    grid=grid_bounds(drawings,box)
    if not grid:return
    x0,y0,x1,y1=grid
    units=(y1-y0)/(hi-lo)
    zero=y0+hi*units
    ticks=[]
    for x,y,r,b,w,*_ in page.get_text('words'):
        if not x0-92<r<x0+3:continue
        try:value=float(w.replace(',','').replace('−','-'))
        except ValueError:continue
        if abs((y+b)/2-zero+value*units)<3.6:ticks.append(value)
    if len(set(ticks))<3 or abs(min(ticks)-lo)>1e-7 or abs(max(ticks)-hi)>1e-7:return
    labels=[str(v) for v in chart.plots[0].categories]
    if not labels:return
    series=[]
    for s in chart.series:
        rgb=s._element.xpath('./c:spPr/a:solidFill/a:srgbClr/@val')
        if len(rgb)!=1 or s._element.xpath('./c:dPt'):return
        series.append((s,tuple(bytes.fromhex(rgb[0]))))
    if len({rgb for s,rgb in series})!=len(series):return
    results=[]
    for s,rgb in series:
        values=list(s.values)
        if len(values)!=len(labels):return
        grouped=[[] for _ in labels]
        for obj in drawings:
            region=obj['rect'];fill=obj.get('fill')
            if not fill or len(fill)!=3 or any(abs(255*a-b)>3 for a,b in zip(fill,rgb)):continue
            if region.width<.05 or region.x0<x0-1 or region.x1>x1+1 or region.y0<y0-1 or region.y1>y1+1:continue
            if min(abs(region.y0-zero),abs(region.y1-zero))>1.2:continue
            idx=int(((region.x0+region.x1)/2-x0)*len(labels)/(x1-x0))
            if not 0<=idx<len(labels):continue
            tip=region.y0 if abs(region.y1-zero)<=abs(region.y0-zero) else region.y1
            grouped[idx].append((zero-tip)/units)
        details=[]
        for value,label,seen in zip(values,labels,grouped):
            if value is None:
                state='unexpected mark' if seen else 'missing'
            elif value==0 and not seen:
                state='zero without a visible mark'
            elif len(seen)!=1:state='missing or multiple marks'
            else:
                correct_sign=(value==0 and abs(seen[0])*units<.2) or value*seen[0]>0
                state='matched' if correct_sign and abs(value-seen[0])*units<=1.5 else 'mismatch'
            details.append(dict(label=label,native=value,rendered=[round(x,5) for x in seen],state=state))
        counted=[d for d in details if d['state'] not in ('missing','zero without a visible mark')]
        results.append(dict(name=s.name,expected=len(counted),visible=sum(map(len,grouped)),
            values_from_height=[round(v,5) for cell in grouped for v in cell],zero_y_pt=round(zero,3),
            matched=sum(d['state']=='matched' for d in counted),categories=details))
    return results or None


def assess_axes(deck,pdf_path,pages):
    """Check the saved editable range and, where supported, the actual projection."""
    reports=[]
    pdf=None
    if pdf_path:
        try:
            import fitz
            pdf=fitz.open(pdf_path)
        except (ImportError,OSError,RuntimeError):pass
    try:
        for i,slide in enumerate(deck.slides,1):
            if i not in pages:continue
            for shape in slide.shapes:
                if not shape.has_chart:continue
                chart=shape.chart
                extent=category_range(chart)
                if not extent:continue
                left,right,_=extent
                state=axis_state(chart)
                lo,hi=state['minimum'],state['maximum']
                row=dict(page=i,chart=shape.name,axis=state,data_limits=[left,right],projection='unmeasured')
                clipped=(lo is not None and left<lo-1e-11) or (hi is not None and right>hi+1e-11)
                row['scale']='clipped' if clipped else 'within_bounds'
                if pdf and i<=len(pdf):
                    page=pdf[i-1]
                    sx,sy=page.rect.width/deck.slide_width,page.rect.height/deck.slide_height
                    box=(shape.left*sx,shape.top*sy,(shape.left+shape.width)*sx,(shape.top+shape.height)*sy)
                    bars=check_columns(chart,page,box,page.get_drawings())
                    if bars:
                        row['columns']=bars
                        row['projection']='matched' if all(r['matched']==r['visible']==r['expected'] for r in bars) else 'mismatch'
                reports.append(row)
    finally:
        if pdf:pdf.close()
    return reports
