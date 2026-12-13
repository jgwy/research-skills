"""Verify a numeric operand at a specified CSV/TSV record and column."""
import csv
import io
import re
from pathlib import Path
from urllib.parse import parse_qs

import fxlib
from fx_evidence import NUMBER, match_value, normalize


def header_unit(name):
    """A table may place an SI unit in brackets, parentheses, or a suffix."""
    parts = re.findall(r'\[([^\]]+)\]|\(([^)]+)\)|[_\s]([^_\s]+)$', name)
    for group in reversed(parts):
        unit = next((value.strip() for value in group if value), '')
        try:
            fxlib.parse_unit(unit)
            return unit
        except ValueError:
            continue
    return ''


class TableEvidence:
    def __init__(self, work, allowed_files):
        root = Path(work, 'tabular_input_root.txt')
        self.root = Path(root.read_text().strip()) if root.is_file() else None
        self.allowed = {name for name in allowed_files if Path(name).suffix.lower() in {'.csv', '.tsv'}}
        self.cache = {}

    def check(self, item, paragraph_text):
        source = str(item.get('source_id') or '')
        name, _, fragment = source.partition('#')
        if name not in self.allowed or self.root is None:
            return match_value(item, paragraph_text)
        signature = tuple(str(item.get(k, '')) for k in ('source_id', 'value', 'unit', 'temperature', 'quote'))
        if signature not in self.cache:
            self.cache[signature] = self.read(name, fragment, item)
        return self.cache[signature]

    def read(self, name, fragment, item):
        path = (self.root / name).resolve()
        bad = lambda reason: {'verified': False, 'reason': reason}
        if not path.is_relative_to(self.root.resolve()):
            return bad('Tabular source is outside the identified input directory.')
        keys = parse_qs(fragment, keep_blank_values=True)
        if set(keys) - {'row', 'column'} or any(len(v) != 1 for v in keys.values()):
            return bad('Use #row=2&column=column_name to cite a cell.')
        row_id = keys.get('row', [''])[0]
        col = keys.get('column', [''])[0]
        quote = item.get('quote') or ''
        if row_id and (not row_id.isdigit() or int(row_id) < 2):
            return bad('Data records start at row 2, after the header.')
        if not row_id and not quote:
            return bad('A filename alone does not identify a table record; cite a row or its exact full-record quote.')
        delim = '\t' if path.suffix.lower() == '.tsv' else ','
        try:
            quoted = list(csv.reader(io.StringIO(quote), delimiter=delim, strict=True)) if quote else []
            if quote and len(quoted) != 1:
                return bad('Use one quoted table record.')
            with path.open(encoding='utf-8-sig', newline='') as stream:
                table = csv.reader(stream, delimiter=delim)
                header = next(table, [])
                if col and header.count(col) != 1:
                    return bad('The cited column is missing or ambiguous.')
                candidates = [header.index(col)] if col else list(range(len(header)))
                found = []
                for ordinal, row in enumerate(table, start=2):
                    if row_id and ordinal != int(row_id):
                        continue
                    if quoted and quoted[0] != row:
                        if row_id:
                            return bad('The supplied quote does not match the designated row.')
                        continue
                    found.append((ordinal,row))
                    if row_id or len(found)>1:
                        break
        except (OSError, UnicodeError, csv.Error) as exc:
            return bad('Could not read cited table: '+str(exc))
        if len(found) != 1:
            return bad('The table record is absent or the quoted row is not unique.')
        ordinal,row = found[0]
        checks = []
        for j in candidates:
            if j >= len(row) or not NUMBER.fullmatch(normalize(row[j])):
                continue
            unit = header_unit(header[j])
            candidate = match_value(dict(item,quote=''), row[j]+' '+unit)
            if candidate['verified']:
                candidate.update(file=name, row=ordinal, column=header[j], header_unit=unit)
                checks.append(candidate)
        if len(checks) != 1:
            return bad('No unique matching signed numeric cell in the cited row and column.')
        return checks[0]
