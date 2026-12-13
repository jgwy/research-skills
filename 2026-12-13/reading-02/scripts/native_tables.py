"""Read native delimited source tables with displayed strings and source-line coordinates."""
import csv
import os
from pathlib import Path


def read_delimited(path):
    path = Path(path)
    delimiter = '\t' if path.suffix.lower() == '.tsv' else ','
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, delimiter=delimiter)
        header = next(reader, [])
        if len(header) < 2 or len(set(header)) != len(header) or any(not x.strip() for x in header):
            raise ValueError('A unique nonempty header is needed for each column.')
        rows, lines = [], []
        for row in reader:
            if not any(row):
                continue
            if len(row) != len(header):
                raise ValueError(f'Line {reader.line_num}: {len(row)} fields for {len(header)} headings')
            rows.append(row)
            lines.append(reader.line_num)
        return header, rows, lines


def native_table_items(folder, existing):
    base = Path(folder)
    result, problems = [], []
    for path in sorted(base.rglob('*')):
        if path.suffix.lower() not in {'.csv', '.tsv'} or not path.is_file():
            continue
        name = path.relative_to(base).as_posix()
        if name in existing:
            continue
        try:
            header, rows, lines = read_delimited(path)
        except (ValueError,UnicodeError,csv.Error,OSError) as e:
            problems.append(f'{name}: {e}')
            continue
        content = '\n'.join('\t'.join(r) for r in [header, *rows])
        result.append({'paragraph_id':name,'type':'table','file':name,'text':content,'record':{
            'header':header,'rows':rows,'source_lines':lines,'caption':f'Native source: {name}'}})
    return result, problems
