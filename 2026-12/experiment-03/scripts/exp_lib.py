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
    with open(path, encoding='utf-8-sig', errors='replace') as fh:
        return json.load(fh)


def case_id_of(case, fallback='unknown_case'):
    return case_id_value(case, fallback)


def contract_fields(case):
    """Return a list of (field, description) from whatever output_contract shape the case uses."""
    return contract_items(find_contract(case))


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


# ---- contract normaliser (shared shape handling; any output_contract form -> ordered field names)
CONTRACT_KEYS = ('output_contract', 'outputContract', 'output_schema', 'required_outputs', 'expected_output',
                 'expectedOutput', 'outputs', 'deliverables')
CASE_ID_KEYS = ('case_id', 'caseId', 'id')
ID_LIKE = re.compile(r'[^\s。；;!?！？]+(?: [^\s。；;!?！？]+){0,2}')


def case_dict(case):
    """case.json may be a dict or a one-element list of dicts."""
    if isinstance(case, list):
        case = next((x for x in case if isinstance(x, dict)), {})
    return case if isinstance(case, dict) else {}


def find_contract(case):
    """The contract object: top-level key, else the same keys one level down (e.g. requirements.output_contract)."""
    case = case_dict(case)
    for k in CONTRACT_KEYS:
        if case.get(k) not in (None, '', [], {}):
            return case[k]
    for v in case.values():
        if isinstance(v, dict):
            for k in CONTRACT_KEYS:
                if v.get(k) not in (None, '', [], {}):
                    return v[k]
    return None


_LEAD = re.compile(r'\b(?:return|following|below|must|should|shall|contains?|containing|includ(?:e|es|ing)|json|fields?|keys?)\b'
                   r'|以下|如下|下列|字段|请', re.I)
_HEAD = re.compile(r'(?:output|required|returned|expected|result|json)\s+(?:fields?|keys?|sections?)|fields?|keys?|.{0,12}(?:以下|如下|下列).{0,8}|.{0,8}字段', re.I)
_PROSE = re.compile(r'(?:return|write|give|provide|produce|submit|explain|describe|answer|use|keep|make|list|state|include|'
                    r'fill|do|please)\b|.*\b(?:must|should|shall|please|needs?)\b', re.I)
_NOT_FIELDS = {'json', 'object', 'csv', 'and', 'the', 'this', 'that', 'all', 'each', 'every', 'with', 'for', 'its', 'their',
               'units', 'numbers', 'file', 'files'}


def _is_prose(t):
    """A sentence or instruction rather than a field name."""
    if re.search(r'[\u4e00-\u9fff]', t):
        return bool(re.search(r'[。！？]', t)) or len(t) > 24 or t.startswith('请') or bool(re.search(r'返回|包含', t))
    w = len(t.split())
    if w >= 2 and (t[-1] in '.!?' or re.match(r'(?:see|keep|one|two|three|an?|\d+)\s', t, re.I)
                   or re.match(r'json\s+(?:including|with|containing|that|which|having)\b', t, re.I)
                   or re.search(r'\w\.(?:md|json|csv|pdf|docx|xlsx|txt|html)\b', t)):
        return True
    if w >= 2 and re.match(r'(?:return|write|provide|produce|submit|deliver|please|explain|describe)\b', t, re.I):
        return True
    if w >= 4 and re.match(r'(?:(?:an?|one)\s+)?json\b', t, re.I):
        return True
    return w > 6 or (w >= 3 and (t[-1:] in '.!?' or bool(_PROSE.match(t)) or bool(re.search(r'\bcontaining\b', t, re.I))))


CURVE_EXT = ('.csv', '.tsv', '.txt', '.dat')
_IDENT = r'[A-Za-z_][A-Za-z0-9_]{2,}'
_NEG = re.compile(r"\b(?:not|never|without)\b|n't\b|不要|不得|勿", re.I)
_OUT = re.compile(r'\b(?:return|deliver|provide|output|produce|submit|give|report|(?:must|should|shall) (?:contain|include|have))\b|返回|输出|提供|提交', re.I)
_CUE = re.compile(r'\bjson\b[^,:]*?\b(?P<verb>containing|contains?|with|including|includes?|having|has)\b'
                  r'|\b(?:with|containing|including|following|these|required)\s+(?:\w+\s+)?(?=(?:fields?|keys?|sections?)\b)', re.I)
_CUE_TAIL = re.compile(r'\s*(?:(?:exactly|only|the|following|these|required)\s+)*(?P<f>(?:fields?|keys?|sections?)\b)?'
                       r'\s*(?:(?P<n>named|called)\b|are\b)?\s*(?P<c>:)?\s*', re.I)


def _marked(t):
    return '_' in t.strip('_') or bool(re.fullmatch(r'[a-z]+(?:[A-Z][a-z0-9]+)+', t))


def _names(parts, plain):
    """All items when the whole list is identifiers (plain words count only where `plain`), else the marked ones."""
    ok = [t for t in parts if re.fullmatch(_IDENT, t) and t.lower() not in _NOT_FIELDS]
    marked = [t for t in ok if _marked(t)]
    whole = len(ok) == len(parts) and all(_marked(t) or re.fullmatch(r'[a-z][a-z0-9]+', t) for t in ok)
    return ok if whole and (marked or (plain and len(ok) >= 3)) else marked


def _sentence_fields(s):
    """Field names that a sentence states as names: code-quoted names, a list after 'JSON ... containing' or
    '... fields/keys', or a list with a marked identifier (a_b, aB) after an output verb. Most other prose gives nothing."""
    res = []
    for sent in re.split(r'(?<=[.!?])\s+|[。！？\n;；]+', s):
        cjk = bool(re.search(r'[一-鿿]', sent))
        struct = re.search(r'\bjson\b|\b(?:fields?|keys?|sections?)\b|字段', sent, re.I)
        q = [(m, m.group(2) or m.group(3)) for m in re.finditer(r'(`)([A-Za-z_]\w*)`|["“\'](' + _IDENT + r')["”\']', sent)]
        q = [(m, t) for m, t in q if t.lower() not in _NOT_FIELDS]
        if q and not _NEG.search(sent[:q[0][0].start()]) and (
                struct or (_OUT.search(sent) and any(m.group(1) or _marked(t) for m, t in q))):
            res += [t for _, t in q]
            continue
        cue = None if cjk else _CUE.search(sent)
        if cue:
            if _NEG.search(sent[:cue.start()]):
                continue
            t = _CUE_TAIL.match(sent, cue.end())
            plain = (cue.group('verb') or '').lower().startswith('contain') or bool(t.group('f') and (t.group('c') or t.group('n')))
            parts = [re.sub(r'^(?:and|or|the|an?)\s+', '', x.strip().rstrip('.!?:'), flags=re.I)
                     for x in re.split(r',|;|\s+and\s+|\s+or\s+|&', sent[t.end():])]
            res += _names([x for x in parts if x], plain)
        elif _OUT.search(sent) or (cjk and struct):
            sep = r'\s*(?:[,，、]|和|与|及|以及)\s*' if cjk else r'(?:\s*,\s*(?:and\s+)?|\s+and\s+)'
            for m in re.finditer(_IDENT + '(?:' + sep + _IDENT + ')+', sent):
                parts = [t for t in re.findall(_IDENT, m.group(0)) if t.lower() != 'and']
                got = _names(parts, cjk)
                if not _NEG.search(sent[:m.start()]) and len(parts) >= 2 and (len(parts) >= 3 or got == [t for t in parts if _marked(t)] and len(got) >= 2):
                    res += got
    return res


def _text_fields(s):
    """Field names in a free-text contract: one per line / ';' part, a comma list, or a sentence that lists them."""
    lines = [x for x in re.split(r'[\n;；]+', s) if x.strip()]
    pieces = lines if len(lines) > 1 else re.split(r'[,，、]+', s)
    names, prose = [], False
    bare = re.fullmatch(_IDENT + r'(?:\s+and\s+' + _IDENT + ')+', s)
    if bare:  # 'plan and basis_and_risks'
        return _names([t for t in s.split() if t.lower() != 'and'], False)
    if len(pieces) == 1 and ':' not in s and '：' not in s and len(s.split()) >= 3 and re.search(r'\s(?:and|or)\s', s):
        return _sentence_fields(s)
    for part in pieces:
        part = re.sub(r'^\s*(?:[-*•]|\d+[.)])\s*', '', part).strip().strip('`"\'')
        lead_tail = False
        if ':' in part or '：' in part:
            head, tail = (x.strip() for x in re.split('[:：]', part, maxsplit=1))
            if not tail and _LEAD.search(head) and (len(head.split()) >= 3 or re.search(r'[\u4e00-\u9fff]', head)):
                continue  # a lead-in line such as 'Return JSON with the following fields:'
            # 'Return JSON with fields: a' -> a ; 'trends: direction and size' -> trends
            lead_tail = bool(tail) and (len(head.split()) >= 3 or bool(_HEAD.fullmatch(head)))
            part = (tail if lead_tail else head).strip('`"\'')
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*\.', part):
            part = part[:-1]
        if not part:
            continue
        m = re.match(r'([A-Za-z_][A-Za-z0-9_]{2,})\s+[-–—(]', part)
        if _is_prose(part):
            if m and len(lines) > 1:
                names.append(m.group(1))  # 'plan - what the plan covers ...'
            else:
                prose = True
        elif lead_tail and len(lines) > 1 and re.search(r'[,，、]', part):
            names += [x.strip() for x in re.split(r'[,，、]+', part) if x.strip()]
        else:
            names.append(part)
    if prose:
        said = _sentence_fields(s)
        if len(lines) <= 1 or not names or (said and all(' ' in n for n in names)):
            return said
    return names


def contract_items(oc, _depth=0):
    """[(name, description)] from a list of strings, a list of dicts ({name|key|field|id: ...}), a comma/semicolon/
    newline-separated string (or a JSON string), a dict, or a JSON schema (properties keys, else top-level keys)."""
    import json as _j
    out = []
    if isinstance(oc, str):
        s = oc.strip()
        if s[:1] in '[{':
            try:
                return contract_items(_j.loads(s), _depth + 1)
            except ValueError:
                pass
        out += [(n, '') for n in _text_fields(s)]
    elif isinstance(oc, list):
        for it in oc:
            if isinstance(it, str):
                if it.strip():
                    out.append((it.strip(), ''))
            elif isinstance(it, dict):
                name = it.get('name') or it.get('key') or it.get('field') or it.get('id')
                if name not in (None, ''):
                    rest = {k: v for k, v in it.items() if k not in ('name', 'key', 'field', 'id')}
                    out.append((str(name), _j.dumps(rest, ensure_ascii=False)[:300] if rest else ''))
    elif isinstance(oc, dict) and _depth < 4:
        props = oc.get('properties') if isinstance(oc.get('properties'), dict) else None
        sub = oc.get('fields') if oc.get('fields') is not None else oc.get('required_fields')
        if props:
            out += [(k, _j.dumps(v, ensure_ascii=False)[:300]) for k, v in props.items()]
            out += [(k, 'required') for k in (oc.get('required') or []) if isinstance(k, str) and k not in props]
        elif isinstance(sub, (list, dict, str)) and sub:
            return contract_items(sub, _depth + 1)
        else:
            out += [(k, v if isinstance(v, str) else _j.dumps(v, ensure_ascii=False)[:300]) for k, v in oc.items()]
    seen, res = set(), []
    for k, v in out:
        if k not in seen:
            seen.add(k)
            res.append((k, v))
    return res


def contract_names(case):
    return [k for k, _ in contract_items(find_contract(case))]


def case_id_value(case, fallback=None):
    """case_id | caseId | id, type kept (an int id stays an int)."""
    case = case_dict(case)
    for k in CASE_ID_KEYS:
        v = case.get(k)
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip():
            return v
    v = case.get('case')  # last resort: a short id under 'case' (never a paragraph)
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    if isinstance(v, str) and len(v.strip()) <= 64 and ID_LIKE.fullmatch(v.strip()):
        return v
    return fallback
