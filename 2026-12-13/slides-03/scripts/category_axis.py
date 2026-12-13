"""Reconcile a native chart scale with replacement measurements and inspect the saved plot."""
from math import ceil, floor, isfinite, log10

from pptx.util import Pt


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
    if spec.get('data_format'):
        plot=chart.plots[0]
        add=not plot.has_data_labels
        plot.has_data_labels=True
        if add: plot.data_labels.font.size=Pt(12)
        plot.data_labels.number_format=spec['data_format']
        plot.data_labels.number_format_is_linked=False
    return dict(before=previous,after=axis_state(chart),data_limits=[left,right],decision=reason)




def category_labels(chart,spec):
    name=spec.get('category_title') or spec.get('x_axis_title')
    if name:
        ax=chart.category_axis
        ax.has_title=True
        if ax.axis_title.text_frame.text!=name:ax.axis_title.text_frame.text=name
        for p in ax.axis_title.text_frame.paragraphs:p.font.size=Pt(spec.get('axis_pt',14))
    return align_axis(chart,spec)
