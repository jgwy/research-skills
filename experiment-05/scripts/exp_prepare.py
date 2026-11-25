#!/usr/bin/env python3
"""Step 1: inventory every input file, extract text/tables with locators, write a contract-complete draft result.json.

Usage: python3 exp_prepare.py [--input /input] [--work /app/work] [--out /app/output] [--task-type NAME]
Prints a compact summary (< 7 KB). Full inventory: <work>/inventory.md. Extracts: <work>/extract/, tables: <work>/tables/.
"""
import argparse
import collections
import csv
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp_lib as L  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)


def extract_file(path, rel, work):
    ext = os.path.splitext(path)[1].lower()
    base = L.safe(rel)
    xdir = os.path.join(work, 'extract')
    tdir = os.path.join(work, 'tables')
    info = {'file': rel, 'bytes': os.path.getsize(path), 'kind': ext.lstrip('.') or 'none', 'extract': None,
            'tables': [], 'preview': '', 'warn': ''}
    try:
        if ext == '.json':
            obj = L.load_json(path)
            txt = json.dumps(obj, ensure_ascii=False, indent=1)
            xp = os.path.join(xdir, base + '.txt')
            write(xp, '\n'.join(f'L{i + 1}: {ln}' for i, ln in enumerate(txt.splitlines())))
            info['extract'] = xp
            info['preview'] = '\n'.join(L.json_shape(obj, maxdepth=3)[:40])
            # list-of-records JSON -> CSV table for calculators
            for key, val in ([('', obj)] + (list(obj.items()) if isinstance(obj, dict) else [])):
                if isinstance(val, list) and len(val) >= 2 and all(isinstance(r, dict) for r in val[:50]):
                    cols = []
                    for r in val:
                        for k in r:
                            if k not in cols and not isinstance(r[k], (dict, list)):
                                cols.append(k)
                    if cols:
                        tp = os.path.join(tdir, base + ('__' + L.safe(key) if key else '') + '.csv')
                        os.makedirs(tdir, exist_ok=True)
                        with open(tp, 'w', newline='', encoding='utf-8') as fh:
                            w = csv.writer(fh)
                            w.writerow(cols)
                            for r in val:
                                w.writerow([L.fmt_cell(r.get(c)) for c in cols])
                        info['tables'].append(tp)
        elif ext in L.TABLE_EXT:
            with open(path, encoding='utf-8', errors='replace', newline='') as fh:
                raw = fh.read()
            delim = '\t' if ext in ('.tsv', '.tab') or raw.count('\t') > raw.count(',') else ','
            rows = list(csv.reader(raw.splitlines(), delimiter=delim))
            tp = os.path.join(tdir, os.path.splitext(base)[0] + '.csv')
            os.makedirs(tdir, exist_ok=True)
            with open(tp, 'w', newline='', encoding='utf-8') as fh:
                csv.writer(fh).writerows(rows)
            info['tables'].append(tp)
            xp = os.path.join(xdir, base + '.txt')
            write(xp, '\n'.join(f'L{i + 1}: ' + ' | '.join(r) for i, r in enumerate(rows)))
            info['extract'] = xp
            head = [', '.join(r[:12]) for r in rows[:4]]
            info['preview'] = f'{len(rows)} rows x {max((len(r) for r in rows), default=0)} cols\n' + '\n'.join(h[:200] for h in head)
        elif ext in L.WORKBOOK_EXT:
            sheets, how = L.read_workbook(path)
            lines = [f'workbook ({how}), {len(sheets)} sheets']
            xt = []
            for name, rows in sheets.items():
                rows = L.trim_rows(rows)
                tp = os.path.join(tdir, base + '__' + L.safe(name) + '.csv')
                os.makedirs(tdir, exist_ok=True)
                with open(tp, 'w', newline='', encoding='utf-8') as fh:
                    w = csv.writer(fh)
                    for r in rows:
                        w.writerow([L.fmt_cell(v) for v in r])
                info['tables'].append(tp)
                ncols = max((len(r) for r in rows), default=0)
                first = [L.fmt_cell(v) for v in (rows[0] if rows else [])][:10]
                lines.append(f'  sheet "{name}": {len(rows)} rows x {ncols} cols; row1: {", ".join(first)[:150]}')
                xt.append(f'=== sheet {name} ===')
                for i, r in enumerate(rows):
                    xt.append(f'{name}!R{i + 1}: ' + ' | '.join(L.fmt_cell(v) for v in r))
            xp = os.path.join(xdir, base + '.txt')
            write(xp, '\n'.join(xt))
            info['extract'] = xp
            info['preview'] = '\n'.join(lines[:16])
        elif ext == '.pdf':
            pages, how = L.pdf_pages(path)
            xp = os.path.join(xdir, base + '.txt')
            write(xp, '\n'.join(f'=== p{i + 1} ===\n{t}' for i, t in enumerate(pages)))
            info['extract'] = xp
            first = ' '.join(' '.join(pages[:1]).split())[:300] if pages else ''
            info['preview'] = f'PDF {len(pages)} pages via {how}, {sum(len(p) for p in pages)} chars. Starts: {first}'
            if not pages:
                info['warn'] = 'no text extracted (scanned PDF without OCR?)'
        elif ext == '.docx':
            paras = L.docx_text(path)
            xp = os.path.join(xdir, base + '.txt')
            write(xp, '\n'.join(f'P{i + 1}: {p}' for i, p in enumerate(paras)))
            info['extract'] = xp
            info['preview'] = f'DOCX {len(paras)} paragraphs. Starts: ' + ' '.join(paras[:2])[:300]
        elif ext == '.mat':
            vars_, how = L.mat_vars(path)
            lines = [f'MAT file via {how}: {len(vars_)} variables']
            for k, v in vars_.items():
                shape = getattr(v, 'shape', None)
                dt = getattr(v, 'dtype', type(v).__name__)
                lines.append(f'  {k}: shape={shape} dtype={dt}')
                try:
                    import numpy as np
                    a = np.asarray(v)
                    if a.dtype.kind in 'fiub' and a.ndim in (1, 2) and a.size > 0:
                        tp = os.path.join(tdir, base + '__' + L.safe(k) + '.csv')
                        os.makedirs(tdir, exist_ok=True)
                        np.savetxt(tp, a if a.ndim == 2 else a.reshape(-1, 1), delimiter=',', fmt='%.10g')
                        info['tables'].append(tp)
                except Exception:
                    pass
            info['preview'] = '\n'.join(lines[:20])
            xp = os.path.join(xdir, base + '.txt')
            write(xp, '\n'.join(lines))
            info['extract'] = xp
        elif ext in L.TEXT_EXT or ext == '':
            with open(path, encoding='utf-8', errors='replace') as fh:
                lines = fh.read().splitlines()
            if ext == '' and lines and sum(1 for c in ''.join(lines[:5]) if ord(c) < 9) > 0:
                info['warn'] = 'binary-looking file'
            xp = os.path.join(xdir, base + '.txt')
            write(xp, '\n'.join(f'L{i + 1}: {ln}' for i, ln in enumerate(lines)))
            info['extract'] = xp
            nonempty = [ln for ln in lines if ln.strip()]
            info['preview'] = f'{len(lines)} lines. ' + ' / '.join(x.strip()[:110] for x in nonempty[:4])
        else:
            info['preview'] = 'binary or unsupported type; not extracted'
            info['warn'] = 'not extracted'
    except Exception as e:  # never stop the inventory on one bad file
        info['warn'] = f'extraction failed: {type(e).__name__}: {str(e)[:160]}'
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='/input')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--task-type', default='experiment_design')
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)

    cp = L.find_case(a.input)
    case = {}
    if cp:
        try:
            case = L.load_json(cp)
        except Exception as e:
            print(f'WARN case.json unreadable: {e}')
    cid = L.case_id_of(case)
    fields = L.contract_fields(case)

    # walk files; group large families (e.g. hundreds of raw traces)
    files = []
    for root, dirs, fs in os.walk(a.input):
        dirs.sort()
        for f in sorted(fs):
            p = os.path.join(root, f)
            if os.path.abspath(p) == os.path.abspath(cp or '') or f == 'task.md' and root == a.input:
                continue
            files.append(p)
    fam = collections.defaultdict(list)
    for p in files:
        fam[(os.path.dirname(p), os.path.splitext(p)[1].lower())].append(p)

    infos, groups, notex = [], [], []
    for (d, ext), ps in sorted(fam.items()):
        if len(ps) > 12:
            relg = os.path.relpath(d, a.input)
            groups.append({'dir': relg, 'ext': ext, 'count': len(ps),
                           'examples': [os.path.basename(x) for x in ps[:3]] + ['...', os.path.basename(ps[-1])],
                           'total_bytes': sum(os.path.getsize(x) for x in ps)})
            inf = extract_file(ps[0], os.path.relpath(ps[0], a.input), a.work)
            how = 'read them from /input'
            if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data_profile.py')) and ext in L.CURVE_EXT:
                how = 'run data_profile.py traces on them'
            groups[-1]['not_extracted'] = len(ps) - 1
            inf['group_note'] = f'first of {len(ps)} {ext} files in {relg}/; the other {len(ps) - 1} are listed, not extracted: {how}'
            notex.append(f'WARN {len(ps) - 1} of {len(ps)} {ext or "extension-less"} files in {relg}/ are listed but not extracted: {how}')
            infos.append(inf)
        else:
            for p in ps:
                infos.append(extract_file(p, os.path.relpath(p, a.input), a.work))

    # draft result.json (contract complete from the start)
    now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    draft = {'case_id': cid}
    for k, desc in fields:
        if k == 'case_id':
            continue
        draft[k] = {'status': 'pending', 'note': 'draft written by exp_prepare.py before analysis; replaced by exp_finalize.py'}
    draft['status'] = {'state': 'draft', 'reason': 'inventory done, analysis pending', 'updated_utc': now}
    draft['sources'] = [i['file'] for i in infos] + [f"{g['dir']}/*{g['ext']} ({g['count']} files)" for g in groups]
    rp = os.path.join(a.out, 'result.json')
    if not os.path.exists(rp):
        write(rp, json.dumps(draft, ensure_ascii=False, indent=1))

    meta = {'case_path': cp, 'case_id': cid, 'contract_fields': [k for k, _ in fields], 'task_type': a.task_type,
            'files': [{k: v for k, v in i.items() if k != 'preview'} for i in infos], 'groups': groups,
            'prepared_utc': now}
    write(os.path.join(a.work, 'prep.json'), json.dumps(meta, ensure_ascii=False, indent=1))

    # full inventory
    inv = [f'# Inventory of {a.input} (case_id {cid})', '', f'case.json: {cp}', '', '## output_contract']
    inv += [f'- `{k}`: {str(d)[:400]}' for k, d in fields] or ['- (none found: use the task.md output table)']
    inv += ['', '## case.json other keys']
    if isinstance(case, dict):
        for k, v in case.items():
            if k in ('output_contract',):
                continue
            s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            inv.append(f'- `{k}`: {s[:1500]}')
    inv += ['', '## files']
    for i in infos:
        inv.append(f"### {i['file']} ({i['bytes']} B) {i.get('group_note', '')}")
        inv.append(f"extract: {i['extract']}  tables: {', '.join(i['tables'][:12])}")
        if i['warn']:
            inv.append(f"WARN: {i['warn']}")
        inv.append('```\n' + i['preview'] + '\n```')
    for g in groups:
        inv.append(f"### group {g['dir']}/*{g['ext']}: {g['count']} files, {g['total_bytes']} B; e.g. {', '.join(g['examples'])}")
    inv += notex
    write(os.path.join(a.work, 'inventory.md'), '\n'.join(inv))

    # compact console summary
    out = [f'CASE {cid}  ({cp})', 'CONTRACT FIELDS: ' + (', '.join(k for k, _ in fields) or 'none in case.json -> use task.md table')]
    if isinstance(case, dict):
        for k in ('task_instruction', 'instruction', 'task', 'goal', 'research_goal', 'question', 'scenario', 'task_type'):
            if isinstance(case.get(k), str):
                out.append(f'{k.upper()}: {case[k][:900]}')
        other = [k for k in case if k not in ('task_instruction', 'instruction', 'task', 'goal', 'research_goal', 'question',
                                              'scenario', 'task_type', 'output_contract', 'case_id')]
        if other:
            out.append('OTHER CASE KEYS: ' + ', '.join(other) + '  (full values in inventory.md)')
    out += notex
    out.append(f'FILES ({len(infos)} extracted, {len(groups)} large groups):')
    budget = 4200
    for i in infos:
        line = f"- {i['file']} [{i['kind']}, {i['bytes']} B] {i.get('group_note', '')} {('WARN ' + i['warn']) if i['warn'] else ''}"
        prev = i['preview'].replace('\n', ' | ')
        prev = prev[:min(420, max(120, budget // max(1, len(infos))))]
        out.append(line.strip())
        out.append('    ' + prev)
    for g in groups:
        out.append(f"- GROUP {g['dir']}/*{g['ext']}: {g['count']} files ({', '.join(g['examples'])})")
    out.append(f'Wrote {rp} (draft, contract complete), {a.work}/inventory.md, extracts in {a.work}/extract/, tables in {a.work}/tables/')
    txt = '\n'.join(out)
    if len(txt) > 6800:
        txt = txt[:6600] + '\n... (cut; cat /app/work/inventory.md for the rest)'
    print(txt)


if __name__ == '__main__':
    main()
