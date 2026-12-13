"""Shared loaders for the experiment-design skills (stdlib first; optional libraries are guarded).

Every extractor writes a plain-text extract with stable locators so that later steps can cite
`<file> p<page>` (PDF), `<file> L<line>` (text), `<file>:<sheet>!R<row>` (workbooks) or
`<file>:$.path` (JSON) and so that the finalizer can verify quotes against the extract.
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET

TEXT_EXT = {'.txt', '.md', '.markdown', '.rst', '.m', '.py', '.r', '.log', '.yaml', '.yml', '.ini', '.cfg',
            '.tex', '.bib', '.html', '.htm', '.xml', '.sh', '.toml', '.dat', '.out', '.prn'}
TABLE_EXT = {'.csv', '.tsv', '.tab'}
WORKBOOK_EXT = {'.xlsx', '.xlsm', '.xls', '.ods'}


def safe(name):
    return re.sub(r'[^A-Za-z0-9._-]+', '_', name).strip('_')[:120] or 'file'


def find_case(input_dir):
    p = os.path.join(input_dir, 'case.json')
    if os.path.isfile(p):
        return p
    for root, _, files in os.walk(input_dir):
        for f in files:
            if f == 'case.json':
                return os.path.join(root, f)
    for root, _, files in os.walk(input_dir):
        for f in sorted(files):
            if f.endswith('.json') and 'case' in f.lower():
                return os.path.join(root, f)
    return None


def load_json(path):
    with open(path, encoding='utf-8', errors='replace') as fh:
        return json.load(fh)


def case_id_of(case, fallback='unknown_case'):
    if isinstance(case, dict):
        for k in ('case_id', 'caseId', 'id', 'case'):
            v = case.get(k)
            if isinstance(v, (str, int)) and str(v).strip():
                return str(v)
    return fallback


def contract_fields(case):
    """Return a list of (field, description) from whatever output_contract shape the case uses."""
    oc = None
    if isinstance(case, dict):
        for k in ('output_contract', 'outputContract', 'output_schema', 'required_outputs', 'outputs', 'deliverables'):
            if k in case:
                oc = case[k]
                break
    out = []
    if isinstance(oc, dict):
        props = oc.get('properties') if isinstance(oc.get('properties'), dict) else None
        req = oc.get('required') if isinstance(oc.get('required'), list) else None
        fields = oc.get('fields') or oc.get('required_fields')
        if props:
            for k, v in props.items():
                out.append((k, json.dumps(v, ensure_ascii=False)[:300]))
            for k in req or []:
                if k not in props:
                    out.append((k, 'required'))
        elif isinstance(fields, (list, dict)):
            return contract_fields({'output_contract': fields})
        else:
            for k, v in oc.items():
                out.append((k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)[:300]))
    elif isinstance(oc, list):
        for it in oc:
            if isinstance(it, str):
                out.append((it, ''))
            elif isinstance(it, dict):
                name = it.get('name') or it.get('field') or it.get('key') or it.get('id')
                if name:
                    out.append((str(name), json.dumps({k: v for k, v in it.items() if k not in ('name', 'field', 'key', 'id')}, ensure_ascii=False)[:300]))
    elif isinstance(oc, str):
        for name in re.findall(r'[A-Za-z_][A-Za-z0-9_]{2,}', oc):
            out.append((name, ''))
    seen, res = set(), []
    for k, v in out:
        if k not in seen:
            seen.add(k)
            res.append((k, v))
    return res


# ---------------------------------------------------------------- JSON structure summary

def json_shape(obj, depth=0, maxdepth=3, path='$'):
    lines = []
    ind = '  ' * depth
    if isinstance(obj, dict):
        lines.append(f'{ind}{path}: object with {len(obj)} keys')
        if depth < maxdepth:
            for k, v in list(obj.items())[:25]:
                if isinstance(v, (dict, list)):
                    lines.extend(json_shape(v, depth + 1, maxdepth, f'{path}.{k}'))
                else:
                    s = json.dumps(v, ensure_ascii=False)
                    lines.append(f'{ind}  {path}.{k} = {s[:90]}')
            if len(obj) > 25:
                lines.append(f'{ind}  ... {len(obj) - 25} more keys')
    elif isinstance(obj, list):
        lines.append(f'{ind}{path}: list[{len(obj)}]')
        if obj and depth < maxdepth:
            lines.extend(json_shape(obj[0], depth + 1, maxdepth, f'{path}[0]'))
    else:
        lines.append(f'{ind}{path} = {json.dumps(obj, ensure_ascii=False)[:90]}')
    return lines


# ---------------------------------------------------------------- workbooks

def _col_index(ref):
    m = re.match(r'([A-Z]+)', ref or '')
    if not m:
        return 0
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx_stdlib(path):
    """Minimal xlsx reader (values only). Returns {sheet_name: rows}."""
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
          'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    z = zipfile.ZipFile(path)
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        root = ET.fromstring(z.read('xl/sharedStrings.xml'))
        for si in root.findall('m:si', ns):
            shared.append(''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])))
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    relmap = {r.get('Id'): r.get('Target') for r in rels}
    out = {}
    for sh in wb.find('m:sheets', ns):
        name = sh.get('name')
        rid = sh.get('{%s}id' % ns['r'])
        target = relmap.get(rid, '')
        target = target.lstrip('/')
        if not target.startswith('xl/'):
            target = 'xl/' + target
        try:
            root = ET.fromstring(z.read(target))
        except KeyError:
            continue
        rows = []
        for row in root.iter('{%s}row' % ns['m']):
            vals = {}
            for c in row.findall('m:c', ns):
                t = c.get('t')
                v = c.find('m:v', ns)
                text = None
                if t == 's' and v is not None:
                    try:
                        text = shared[int(v.text)]
                    except Exception:
                        text = v.text
                elif t == 'inlineStr':
                    text = ''.join(x.text or '' for x in c.iter('{%s}t' % ns['m']))
                elif v is not None:
                    text = v.text
                vals[_col_index(c.get('r'))] = text
            if vals:
                width = max(vals) + 1
                rows.append([vals.get(i) for i in range(width)])
            else:
                rows.append([])
        out[name] = rows
    return out


def read_workbook(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.xlsx', '.xlsm'):
        try:
            import openpyxl  # optional
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            out = {}
            for ws in wb.worksheets:
                out[ws.title] = [list(r) for r in ws.iter_rows(values_only=True)]
            return out, 'openpyxl'
        except Exception:
            return read_xlsx_stdlib(path), 'stdlib-xml'
    try:
        import pandas as pd  # optional, for xls/ods
        sheets = pd.read_excel(path, sheet_name=None, header=None)
        return {k: v.where(v.notna(), None).values.tolist() for k, v in sheets.items()}, 'pandas'
    except Exception as e:
        conv = shutil.which('soffice') or shutil.which('libreoffice')
        if conv:
            tmp = '/tmp/exp_conv'
            os.makedirs(tmp, exist_ok=True)
            subprocess.run([conv, '--headless', '--convert-to', 'xlsx', '--outdir', tmp, path],
                           capture_output=True, timeout=50)
            p2 = os.path.join(tmp, os.path.splitext(os.path.basename(path))[0] + '.xlsx')
            if os.path.exists(p2):
                return read_xlsx_stdlib(p2), 'soffice+stdlib'
        raise RuntimeError(f'cannot read workbook {path}: {e}')


def trim_rows(rows):
    rows = [list(r) for r in rows]
    while rows and not any(v not in (None, '') for v in rows[-1]):
        rows.pop()
    width = 0
    for r in rows:
        for i, v in enumerate(r):
            if v not in (None, ''):
                width = max(width, i + 1)
    return [r[:width] + [None] * (width - len(r[:width])) for r in rows]


def fmt_cell(v):
    if v is None:
        return ''
    if isinstance(v, float):
        return repr(v) if v != int(v) or abs(v) > 1e15 else str(int(v)) if abs(v) < 1e15 else repr(v)
    return str(v)


# ---------------------------------------------------------------- PDF / DOCX

def pdf_pages(path):
    """Return list of page texts. PyMuPDF if present, else pdftotext, else OCR of the first pages."""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        pages = [p.get_text() for p in doc]
        if sum(len(p.strip()) for p in pages) > 50:
            return pages, 'pymupdf'
    except Exception:
        pass
    if shutil.which('pdftotext'):
        try:
            r = subprocess.run(['pdftotext', '-layout', path, '-'], capture_output=True, timeout=50)
            txt = r.stdout.decode('utf-8', 'replace')
            pages = txt.split('\f')
            if pages and not pages[-1].strip():
                pages = pages[:-1]
            if sum(len(p.strip()) for p in pages) > 50:
                return pages, 'pdftotext'
        except Exception:
            pass
    if shutil.which('pdftoppm') and shutil.which('tesseract'):
        tmp = '/tmp/exp_ocr'
        os.makedirs(tmp, exist_ok=True)
        subprocess.run(['pdftoppm', '-r', '150', '-l', '6', '-png', path, os.path.join(tmp, 'pg')],
                       capture_output=True, timeout=55)
        pages = []
        for f in sorted(os.listdir(tmp)):
            if f.startswith('pg') and f.endswith('.png'):
                r = subprocess.run(['tesseract', os.path.join(tmp, f), '-', '-l', 'eng+chi_sim'],
                                   capture_output=True, timeout=55)
                pages.append(r.stdout.decode('utf-8', 'replace'))
        return pages, 'ocr(first 6 pages)'
    return [], 'none'


def docx_text(path):
    z = zipfile.ZipFile(path)
    root = ET.fromstring(z.read('word/document.xml'))
    w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    paras = []
    for p in root.iter(w + 'p'):
        t = ''.join(x.text or '' for x in p.iter(w + 't'))
        if t.strip():
            paras.append(t)
    return paras


def mat_vars(path):
    try:
        import scipy.io as sio
        d = sio.loadmat(path, squeeze_me=True, struct_as_record=False)
        return {k: v for k, v in d.items() if not k.startswith('__')}, 'scipy'
    except NotImplementedError:
        try:
            import h5py
            f = h5py.File(path, 'r')
            return {k: f[k][()] for k in f.keys() if hasattr(f[k], 'shape')}, 'h5py'
        except Exception as e:
            raise RuntimeError(f'v7.3 MAT file and no h5py: {e}')


def norm_ws(s):
    return re.sub(r'\s+', ' ', str(s)).strip().lower()
