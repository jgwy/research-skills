"""Apply a source-linked set of edits in one native deck, then render it once."""
import argparse
import csv
import json
import re
import tempfile
from pathlib import Path

from pptx import Presentation

from chart_source import read_csv
from edit_session import finish, dump
from composition import compose
from category_axis import align_axis, axis_state
from keyed_chart import replace_keyed
from xy_revision import apply_chart, get_slide, one_shape, replace_phrase


def unique_index(labels, key):
    if isinstance(key, int) and 1 <= key <= len(labels):
        return key - 1
    if isinstance(key, str) and labels.count(key) == 1:
        return labels.index(key)
    raise ValueError(f"Expected one table key {key!r}, found {labels.count(key)}.")


def set_text(frame, value):
    if not isinstance(value, str):
        raise ValueError("Supply the formatted text as a string, including any required trailing zero.")
    if not frame.text:
        frame.paragraphs[0].add_run().text = value
        return
    if len(frame.paragraphs) != 1:
        raise ValueError("Use before and after to target a phrase in a multi-paragraph object.")
    replace_phrase(frame, frame.text, value)


def phrase_change(frame, op):
    if 'append' in op:
        paragraph = frame.add_paragraph() if frame.text else frame.paragraphs[0]
        paragraph.add_run().text = op['append']
    elif 'value' in op:
        set_text(frame, op['value'])
    else:
        replace_phrase(frame, op['before'], op['after'])


def csv_table(table, op, folder):
    """Match CSV and table by identity. Missing observations remain explicit."""
    headers = [cell.text for cell in table.rows[0].cells]
    key = op['key']
    key_column = unique_index(headers, key)
    keys = [row.cells[key_column].text for row in list(table.rows)[1:]]
    if not all(keys) or len(keys) != len(set(keys)):
        raise ValueError('Target table needs distinct, nonempty row identifiers.')
    mappings = op['columns']
    skip = set(op.get('skip_rows', []))
    with (folder/op['csv']).open(encoding='utf-8-sig', newline='') as stream:
        data = csv.DictReader(stream)
        key_field = op.get('key_field', key)
        needed = {key_field, *mappings.values()}
        if not needed.issubset(data.fieldnames or []):
            raise ValueError(f'Missing CSV fields: {sorted(needed - set(data.fieldnames or []))}')
        items = {}
        for line, row in enumerate(data, 2):
            index = row[key_field]
            if not index or index in items:
                raise ValueError(f'CSV row {line} has a missing or repeated identifier.')
            items[index] = (line,row)

    edits = []
    for i, key_value in enumerate(keys, 1):
        if key_value in skip:
            continue
        if key_value not in items:
            raise ValueError(f'No source row for {key_value!r}. Specify skip_rows to leave a row untouched.')
        line, row = items[key_value]
        for destination, origin in mappings.items():
            j = unique_index(headers, destination)
            if j == key_column:
                raise ValueError('A keyed update may not change its own identity column.')
            value = row[origin]
            if value is None:
                raise ValueError(f'No source value in record {line}, field {origin}.')
            if value == '':
                value = op.get('missing', '')
            edits.append({'row':i+1, 'column':j+1, 'value':value,
                          'source_row':line, 'row_key':key_value, 'field':origin})
    return edits


def update_table(shape, op, folder):
    table = shape.table
    first_column = [row.cells[0].text for row in table.rows]
    headers = [cell.text for cell in table.rows[0].cells]
    updates = csv_table(table, op, folder) if 'csv' in op else op['cells']
    seen = set()
    changed = []
    for update in updates:
        i = unique_index(first_column, update['row'])
        j = unique_index(headers, update['column'])
        if (i,j) in seen:
            raise ValueError(f'Repeated table edit at row {i+1}, column {j+1}.')
        seen.add((i,j))
        cell = table.cell(i,j)
        if cell.is_spanned:
            raise ValueError('Use the origin of a merged region.')
        if 'before' in update and update['before'] != cell.text:
            raise ValueError(f'Unexpected original cell text at {i+1}, {j+1}.')
        previous = cell.text
        if previous == update['value']:
            continue
        set_text(cell.text_frame,update['value'])
        changed.append({**update,'before':previous, 'row':i+1,'column':j+1})
    return {'change':'Updated native table cells', 'cells':changed}


def update_category(shape, op, folder):
    chart = shape.chart
    if len(chart.plots) != 1 or chart.plots[0]._element.tag.rsplit('}',1)[-1] not in ('barChart','lineChart','areaChart','pieChart'):
        raise ValueError('For numeric X series use kind xy; for a multi-plot chart edit its individual native ranges.')
    data, header, labels, values = read_csv(folder/op['csv'])
    original_axis=axis_state(chart)
    replace_keyed(chart, data, header[1:], labels)
    if 'unit' in op or 'quantity' in op:
        label=op.get('unit','')
        if op.get('quantity'):
            label=op['quantity']+(f' ({label})' if label else '')
        chart.value_axis.has_title = True
        set_text(chart.value_axis.axis_title.text_frame,label)
    axis=align_axis(chart,op)
    if axis: axis['before']=original_axis
    return {'change':'Updated native category chart and linked worksheet',
            'series':header[1:], 'categories':labels, 'value_axis':axis,
            'missing':sum(x is None for v in values for x in v)}


def apply_operation(deck, op, folder):
    if not op.get('source'):
        raise ValueError('Provide a file and location for each operation or a shared source.')
    page = get_slide(deck, op['slide'])
    kind = op['kind']
    if kind == 'xy':
        return apply_chart(deck, op, folder)
    if kind == 'notes':
        frame = page.notes_slide.notes_text_frame
        shape_name = 'Speaker notes'
    else:
        shape = one_shape(page,op['shape'])
        shape_name = shape.name
        if kind == 'text':
            frame = shape.text_frame
    if kind in ('text','notes'):
        old = frame.text
        phrase_change(frame, op)
        change = {'change':'Updated '+kind,'before':old,'after':frame.text}
    elif kind == 'category':
        change = update_category(shape,op,folder)
    elif kind == 'table':
        change = update_table(shape,op,folder)
    else:
        raise ValueError(f'Unknown edit kind: {kind}')
    record = {'slide':op['slide'], 'shape':shape_name, 'source':op['source'], **change}
    if 'csv' in op:
        record['csv'] = Path(op['csv']).name
    return record


def requested_name(plan, case, key, extension):
    value = plan.get(key)
    if value is None:
        # A single explicit deliverable can be recognized even inside a nested path descriptor.
        fields = [case.get(k,{}) for k in ('output_contract','deliverables','outputs')]
        paths = set(re.findall(r'(?<![\w.-])([\w.-]+\.'+extension+r')\b',
                               json.dumps(fields,ensure_ascii=False),re.I))
        if len(paths)==1:
            value=paths.pop()
    if value is None:
        return 'presentation.'+extension
    if Path(value).name != value or not value.lower().endswith('.'+extension):
        raise ValueError(f'{key} needs a filename ending in .{extension} in the output directory.')
    return value


def revise(base, plan_file, case_file, output):
    plan = json.loads(plan_file.read_text(encoding='utf-8'))
    case = json.loads(case_file.read_text(encoding='utf-8'))
    deck = Presentation(base)
    names = {k:requested_name(plan,case,k,ext) for k,ext in [('deck','pptx'),('pdf','pdf')]}
    if (output/names['deck']).resolve()==base.resolve():
        raise ValueError('Write to a directory separate from the input deck.')
    receipts = []
    for i, operation in enumerate(plan.get('edits',[]),1):
        op = {'source':plan.get('source'),**operation}
        try:
            receipts.append(apply_operation(deck,op,plan_file.parent))
        except (ValueError,KeyError,AttributeError,IndexError) as exc:
            raise ValueError(f"Operation {i} on slide {op.get('slide')}: {exc}") from exc
    structure = None
    if any(key in plan for key in ('order','remove','protected')):
        structure=compose(deck,plan,plan_file.parent,receipts)
    elif not receipts:
        raise ValueError('Supply edits or a composition order.')
    with tempfile.TemporaryDirectory() as directory:
        edited = Path(directory)/'changed.pptx'
        receipt = Path(directory)/'receipt.json'
        deck.save(edited)
        dump(receipt, receipts)
        finish(case_file,base,edited,receipt,output,names,plan.get('extra_fields',{}),structure)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--case',type=Path,default=Path('/input/case.json'))
    parser.add_argument('--out',type=Path,default=Path('/app/output'))
    args=parser.parse_args()
    revise(args.base,args.plan,args.case,args.out)
