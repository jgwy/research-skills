"""Editable categorical charts backed by explicitly cited, rectangular source tables."""
import csv
import json
import math
import os
from pathlib import Path



def table_for_label(label, directory):
    index = directory / 'captions.json'
    if not index.is_file():
        return None
    matches = [item for item in json.loads(index.read_text(encoding='utf-8'))
               if item.get('label') == label and item.get('table_csv')]
    if len(matches) == 1:
        path = Path(matches[0]['table_csv'])
        if path.is_file():
            return path
    return None


def merge_header(cells, n):
    """Flatten declared multi-line measurement headers without touching numeric rows."""
    if n == 1:
        return cells
    if n < 1 or n >= len(cells) or len({len(row) for row in cells[:n]}) > 1:
        raise ValueError("Header depth must leave data rows and all header rows must be rectangular.")
    merged = []
    for values in zip(*cells[:n]):
        words = [v.strip() for v in values if v.strip()]
        merged.append(words[-1] if words else '')
    return [merged] + cells[n:]


def materialize(spec, folder, number):
    """Resolve one source table and retain an editable copy beside the final deck."""
    label = spec.get('label', '')
    identified = table_for_label(label, Path(os.environ.get('SLIDE_WORK', '/app/work')) / 'paper')
    source = Path(spec['csv']) if spec.get('csv') else None
    if not source and 'rows' not in spec:
        source = identified
    if source:
        with source.open(newline='', encoding='utf-8-sig') as f:
            cells = list(csv.reader(f))
    else:
        cells = [spec.get('header', [])] + spec.get('rows', [])
    header_rows = int(spec.get('header_rows', 1))
    cells = merge_header(cells, header_rows)
    if len(cells) < 2 or len(cells[0]) < 2:
        raise ValueError(f"Slide {number} requires a CSV, a complete table or an extracted table label.")
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / f'slide-{number:02d}.csv'
    with path.open('w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows(cells)
    from chart_source import read_csv
    data, headers, categories, values = read_csv(path)
    record = {'label':label, 'page':spec.get('page'), 'source':spec.get('source'), 'csv':str(path),
              'series':headers[1:], 'categories':categories, 'unit':spec['unit'],
              'values':dict(zip(headers[1:],values)), 'source_grid':'unavailable'}
    if identified:
        with identified.open(newline='', encoding='utf-8-sig') as f:
            grid = merge_header(list(csv.reader(f)),int(spec.get('source_header_rows',header_rows)))
        if grid:
            header = [v.strip() for v in grid[0]]
            keys = [v.strip() for v in headers[1:]]
            records = [row for row in grid[1:] if row]
            labels = [row[0].strip() for row in records]
            if all(header.count(h)==1 for h in keys) and all(labels.count(str(c).strip())==1 for c in categories):
                mismatches = []
                for column, key in enumerate(keys):
                    for j, category in enumerate(categories):
                        row = records[labels.index(str(category).strip())]
                        i = header.index(key)
                        raw = row[i].strip().replace('−','-') if i<len(row) else ''
                        actual = values[column][j]
                        try:
                            agreed = math.isclose(float(raw), actual, rel_tol=1e-12) if actual is not None else not raw
                        except (TypeError, ValueError):
                            agreed = False
                        if not agreed:
                            mismatches.append({'category':category,'series':key,'paper':raw,'plotted':actual})
                if mismatches:
                    raise ValueError(f'Slide {number} disagrees with the extracted table: {mismatches[:4]}. Check the source.')
                record['source_grid'] = 'matched by series and category'
            else:
                record['source_grid'] = 'different labels or grouping; verify the supplied transcription'
    return data, record


def add_chart(slide, spec, box, floor, number, destination):
    from pptx.enum.chart import XL_LEGEND_POSITION
    from pptx.util import Pt
    from chart_source import TYPES
    if not spec.get('unit') or not (spec.get('source') or spec.get('label')):
        raise ValueError(f'Slide {number} needs an axis label with unit and a source/table label.')
    data, record = materialize(spec, Path(destination).parent/'chart_data', number)
    x, y, width, height = box
    frame = slide.shapes.add_chart(TYPES[spec.get('type','column')],x,y,width,height,data)
    frame.name = spec.get('name') or f"Slide {number} {spec.get('label') or 'comparison'}"
    chart = frame.chart
    chart.has_legend = len(record['series']) > 1
    if chart.has_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(floor)
    chart.value_axis.has_title = True
    chart.value_axis.axis_title.text_frame.text = spec['unit']
    for paragraph in chart.value_axis.axis_title.text_frame.paragraphs:
        paragraph.font.size = Pt(floor)
    chart.value_axis.tick_labels.font.size = Pt(floor)
    chart.category_axis.tick_labels.font.size = Pt(floor)
    record['shape'] = frame.name
    return record
