"""Place a native XY chart in a supplied template rectangle from measured CSV columns."""
import csv
import math
from collections import OrderedDict
from existing_xy import gaps, reconcile_axis, replace_xy, series_ink, xy_axes

from pptx.chart.data import XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_MARKER_STYLE
from pptx.util import Pt


def read_number(value, missing, location):
    text = '' if value is None else str(value).strip()
    if text.casefold() in missing:
        return None
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError(f'{location}: expected a measured number, found {text!r}') from exc
    if not math.isfinite(number):
        raise ValueError(f'{location}: nonfinite measurement {text!r}; declare the missing-data token explicitly')
    return number


def xy_rows(spec, file):
    xcol = spec['x_column']
    groupcol = spec.get('series_column')
    locator = spec.get('locator_column')
    ycols = [spec['y_column']] if groupcol or 'y_column' in spec else spec.get('y_columns')
    if not isinstance(ycols, list) or not ycols or len(set(ycols)) != len(ycols):
        raise ValueError('Supply one y_column, or distinct y_columns for a wide CSV')
    missing = {str(v).strip().casefold() for v in spec.get('missing_tokens', ['', 'NA', 'N/A', 'null'])}
    missing.add('')
    series = OrderedDict()
    receipt = []
    with file.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        required = [xcol, *ycols] + ([groupcol] if groupcol else []) + ([locator] if locator else [])
        if any(fields.count(k) != 1 for k in required):
            raise ValueError(f'{file.name}: columns must resolve uniquely: {required}')
        for row in reader:
            row_no = reader.line_num
            if None in row or any(row[k] is None for k in required):
                raise ValueError(f'{file.name}:{row_no}: inconsistent number of fields')
            x = read_number(row[xcol], missing, f'{file.name}:{row_no} {xcol}')
            for column in ycols:
                label = row[groupcol].strip() if groupcol else column
                if not label:
                    raise ValueError(f'{file.name}:{row_no}: missing series identifier')
                y = read_number(row[column], missing, f'{file.name}:{row_no} {column}')
                points = series.setdefault(label, [])
                status = 'missing X and Y' if x is None and y is None else 'missing X' if x is None else 'missing Y' if y is None else 'observed'
                receipt.append([label, file.name, row_no, xcol, column, x, y, status, row[locator] if locator else None])
                if x is not None:
                    points.append((x, y))
    if not any(y is not None for points in series.values() for _,y in points):
        raise ValueError('No observed XY pair is available to plot')
    # A series with known X and missing Y can still retain its native blank cells.
    # Rows having no numeric X remain on the provenance sheet, outside plotted ranges.
    return OrderedDict((label,points) for label,points in series.items() if points), receipt


def axis_label(axis, spec, prefix, default):
    explicit = spec.get(prefix+'_axis_title')
    if explicit:
        return explicit
    if axis.has_title and not any(prefix+'_'+key in spec for key in ('quantity','unit')):
        current = axis.axis_title.text_frame.text
        if current:
            return current
    quantity = spec.get(prefix+'_quantity', default)
    unit = spec.get(prefix+'_unit')
    return f'{quantity} ({unit})' if unit else quantity


def format_axis(axis, label, spec, prefix, existing):
    if not axis.has_title:
        axis.has_title = True
        new_title = True
    else:
        new_title = False
    frame = axis.axis_title.text_frame
    if frame.text != label:
        if len(frame.paragraphs) == 1 and len(frame.paragraphs[0].runs) == 1:
            frame.paragraphs[0].runs[0].text = label
        else:
            frame.text = label
    for p in frame.paragraphs:
        if 'axis_pt' in spec or new_title or not existing:
            p.font.size = Pt(float(spec.get('axis_pt',13)))
        if spec.get('font'):
            p.font.name = spec['font']
    if 'tick_pt' in spec or not existing:
        axis.tick_labels.font.size = Pt(float(spec.get('tick_pt',11)))
    if spec.get('font'):
        axis.tick_labels.font.name = spec['font']
    if prefix+'_format' in spec:
        axis.tick_labels.number_format = spec[prefix+'_format']
        axis.tick_labels.number_format_is_linked = False


def draw_xy(spec, path, sources, shape=None, slide=None, rectangle=None):
    existing = shape is not None
    series, rows = xy_rows(spec, path)
    names = spec.get('display_names') or {}
    shown_names = [names.get(label,label) for label in series]
    if len(set(shown_names)) != len(series) or not all(isinstance(n,str) and n.strip() for n in shown_names):
        raise ValueError('Displayed XY series names must be distinct and nonempty.')
    chart_data = XyChartData()
    for (label,points), shown in zip(series.items(), shown_names):
        entry = chart_data.add_series(shown)
        for x,y in points:
            entry.add_data_point(x, y)
    if existing:
        bindings = replace_xy(shape.chart,chart_data,series,shown_names,spec)
    else:
        shape = slide.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER,*rectangle,chart_data)
        bindings = [{'source':raw,'display':shown} for raw,shown in zip(series,shown_names)]
    chart = shape.chart
    if spec.get('font'):
        chart.font.name = spec['font']
    if 'chart_title' in spec:
        chart.has_title = bool(spec['chart_title'])
        if chart.has_title:
            chart.chart_title.text_frame.text = spec['chart_title']
    if not existing or 'legend' in spec:
        chart.has_legend = spec.get('legend',len(series)>1)
    if chart.has_legend:
        if not existing:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        if not existing or 'legend_pt' in spec:
            chart.legend.font.size = Pt(float(spec.get('legend_pt',11)))
        if spec.get('font'):
            chart.legend.font.name = spec['font']
    xaxis,yaxis = xy_axes(chart)
    xlab = axis_label(xaxis,spec,'x',spec['x_column'])
    ylab = axis_label(yaxis,spec,'y',spec.get('y_column','Measured response'))
    format_axis(xaxis,xlab,spec,'x',existing)
    format_axis(yaxis,ylab,spec,'y',existing)
    coords = [p for points in series.values() for p in points]
    xscale = reconcile_axis(xaxis,'x',[x for x,y in coords],spec)
    yscale = reconcile_axis(yaxis,'y',[y for x,y in coords if y is not None],spec)
    if any(y is None for _,y in coords):
        gaps(chart)
    symbols = (XL_MARKER_STYLE.CIRCLE,XL_MARKER_STYLE.DIAMOND,XL_MARKER_STYLE.SQUARE,XL_MARKER_STYLE.TRIANGLE)
    for i,(raw,plotted) in enumerate(zip(series,chart.series)):
        colors = spec.get('colors') or {}
        color = colors.get(raw,colors.get(plotted.name))
        if not existing or spec.get('markers_only'):
            plotted.marker.style = symbols[i % len(symbols)]
            plotted.marker.size = int(spec.get('marker_size',6))
            plotted.format.line.fill.background()
        elif 'marker_size' in spec:
            plotted.marker.size = int(spec['marker_size'])
        if color:
            rgb = RGBColor.from_string(color.lstrip('#').upper())
            if existing and not spec.get('markers_only') and not plotted._element.xpath('./c:spPr/a:ln/a:noFill'):
                plotted.format.line.color.rgb = rgb
            plotted.marker.format.fill.solid()
            plotted.marker.format.fill.fore_color.rgb = rgb
            plotted.marker.format.line.color.rgb = rgb
        if existing:
            bindings[i]['colors'] = series_ink(plotted)
    record = {'kind':'native XY scatter','in_place':existing,'x_axis':xlab,'y_axis':ylab,
              'x_scale':xscale,'y_scale':yscale,'x_column':spec['x_column'],
              'input_table':spec['csv'],'sources':sources,'derivation':spec.get('derivation'),
              'series':shown_names,'series_bindings':bindings,'observed_pairs':sum(r[7]=='observed' for r in rows),
              'missing_x':sum(r[5] is None for r in rows),'missing_y':sum(r[6] is None for r in rows),
              '_xy_rows':rows}
    return shape,record


def add_xy(slide, rectangle, spec, folder, sources):
    return draw_xy(spec,folder/spec['csv'],spec.get('sources') or sources,slide=slide,rectangle=rectangle)


def update_xy(shape, path, spec):
    if 'x_column' not in spec:
        raise ValueError('For a native scatter frame specify csv, x_column and y_columns or y_column.')
    return draw_xy(spec,path,spec.get('sources'),shape=shape)[1]
