#!/usr/bin/env python3
"""Compact input scanner & extractor with stable locators. Never writes fake draft result.json.

Usage: python3 scan_case.py [--input /input] [--work /app/work]
Outputs < 7200 chars so tool output is never truncated by an 8 KB harness cap.
"""
import argparse
import collections
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp_lib as L  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)


def extract_one(path, rel, work):
    ext = os.path.splitext(path)[1].lower()
    base = L.safe(rel)
    xp = os.path.join(work, 'extract', base + '.txt')
    info = {'file': rel, 'bytes': os.path.getsize(path), 'extract': xp, 'warn': '', 'text': ''}
    try:
        if ext == '.json':
            obj = L.load_json(path)
            raw = json.dumps(obj, ensure_ascii=False, indent=1)
            txt = '\n'.join(f'L{i+1}: {ln}' for i, ln in enumerate(raw.splitlines()))
        elif ext in L.TABLE_EXT:
            raw = open(path, encoding='utf-8', errors='replace').read()
            delim = '\t' if ext in ('.tsv', '.tab') or raw.count('\t') > raw.count(',') else ','
            rows = list(csv.reader(raw.splitlines(), delimiter=delim))
            txt = '\n'.join(f'L{i+1}: ' + ' | '.join(r) for i, r in enumerate(rows))
        elif ext in L.WORKBOOK_EXT:
            sheets, _ = L.read_workbook(path)
            parts = []
            for sname, rows in sheets.items():
                parts.append(f'=== sheet {sname} ===')
                for i, r in enumerate(L.trim_rows(rows)):
                    parts.append(f'{sname}!R{i+1}: ' + ' | '.join(L.fmt_cell(v) for v in r))
            txt = '\n'.join(parts)
        elif ext == '.pdf':
            pages, how = L.pdf_pages(path)
            txt = '\n'.join(f'=== p{i+1} ===\n{t}' for i, t in enumerate(pages))
            if not pages:
                info['warn'] = f'no text extracted ({how})'
        elif ext == '.docx':
            paras = L.docx_text(path)
            txt = '\n'.join(f'P{i+1}: {p}' for i, p in enumerate(paras))
        elif ext in L.TEXT_EXT or ext == '':
            lines = open(path, encoding='utf-8', errors='replace').read().splitlines()
            txt = '\n'.join(f'L{i+1}: {ln}' for i, ln in enumerate(lines))
        else:
            txt = ''
            info['warn'] = 'binary/unsupported (not extracted)'
        write(xp, txt)
        info['text'] = txt
    except Exception as e:
        info['warn'] = f'{type(e).__name__}: {str(e)[:120]}'
        write(xp, '')
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='/input')
    ap.add_argument('--work', default='/app/work')
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    cp = L.find_case(a.input)
    case = L.load_json(cp) if cp else {}
    cid = L.case_id_of(case)
    fields = L.contract_fields(case)

    files = []
    for root, dirs, fs in os.walk(a.input):
        dirs.sort()
        for f in sorted(fs):
            p = os.path.join(root, f)
            if os.path.abspath(p) == os.path.abspath(cp or '') or (f == 'task.md' and root == a.input):
                continue
            files.append(p)

    infos = [extract_one(p, os.path.relpath(p, a.input), a.work) for p in files]
    meta = {'case_path': cp, 'case_id': cid, 'contract_fields': [k for k, _ in fields],
            'files': [{'file': i['file'], 'bytes': i['bytes'], 'extract': i['extract'], 'warn': i['warn']} for i in infos]}
    write(os.path.join(a.work, 'prep.json'), json.dumps(meta, ensure_ascii=False, indent=1))

    out = [f'CASE_ID: {json.dumps(cid)}', f'CASE_PATH: {cp}',
           'CONTRACT_FIELDS: ' + (', '.join(k for k, _ in fields) or '(none in case.json; use task.md)')]
    if isinstance(case, dict):
        for k in ('task_instruction', 'instruction', 'task', 'goal', 'research_goal', 'question', 'scenario'):
            if isinstance(case.get(k), str):
                out.append(f'{k.upper()}: {case[k]}')
    out.append(f'FILES ({len(infos)}):')
    # Inline full short files so agent saves a whole extra turn!
    total_inline = 0
    for i in infos:
        hdr = f'--- {i["file"]} ({i["bytes"]} B) extract={i["extract"]}' + (f' WARN={i["warn"]}' if i['warn'] else '')
        out.append(hdr)
        t = i['text']
        if t and total_inline + len(t) <= 4600:
            out.append(t)
            total_inline += len(t)
        elif t:
            out.append(t[:600] + f'\n... [read full via {i["extract"]}]')
            total_inline += 600
    msg = '\n'.join(out)
    if len(msg) > 7200:
        msg = msg[:7000] + '\n... [truncated; read /app/work/extract/*]'
    print(msg)


if __name__ == '__main__':
    main()
