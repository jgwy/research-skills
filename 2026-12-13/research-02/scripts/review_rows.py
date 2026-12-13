"""Build an editable review from compact decisions on a registered set of source passages."""
import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def read_register(path, field):
    rows = {}
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, delimiter='\t' if path.suffix.lower()=='.tsv' else ',')
        for row in reader:
            key = row[field].strip()
            if not key or key in rows:
                raise ValueError('Register needs a unique, nonempty record identifier per row')
            rows[key] = (reader.line_num, row)
    return rows


def collect(lines):
    by_label = {}
    for n, raw in enumerate(lines, 1):
        label = re.match(r'^\s*(?:\[([\w.:-]+)\]|([\w.:-]+)\s*\|)\s*(.+)$', raw)
        if label:
            key = label[1] or label[2]
            by_label[key] = (n, label[3]) if key not in by_label else None
    return by_label


def write_table(path, rows):
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def md_table(rows):
    if not rows:
        return []
    def line(values):
        return '| ' + ' | '.join(' '.join(str(x).split()).replace('|', '&#124;') for x in values) + ' |'
    return [line(rows[0]), line(['---'] * len(rows[0]))] + [line(r.values()) for r in rows]


def build(d, root, out):
    def source(name):
        p = (root / name).resolve()
        if root not in p.parents:
            raise ValueError('Use a supplied file under the input directory')
        return p

    case = load(source('case.json'))
    filename, key = d['register']
    reg = read_register(source(filename), key)
    problems, passages, cache = [], {}, {}
    records, studies = [], []
    paper_ids = set()
    units = {}

    def cite(raw, owner):
        ids = raw if isinstance(raw,list) else re.split('[,;]', str(raw or ''))
        names = []
        for address in (str(x).strip() for x in ids):
            if not address or address == '-':
                continue
            file, _, anchor = address.rpartition('#')
            file = file or d.get('text')
            if not file:
                problems.append(f'{owner}: supply FILE#LABEL for {address}')
                continue
            ref = file+'#'+anchor
            if file not in cache:
                lines = source(file).read_text(encoding='utf-8-sig').splitlines()
                cache[file] = (lines, collect(lines))
            lines, indexed = cache[file]
            hit = indexed.get(anchor)
            if anchor not in indexed and re.fullmatch(r'L[1-9]\d*', anchor):
                n = int(anchor[1:])
                if n <= len(lines) and lines[n-1].strip():
                    hit = n, lines[n-1].strip()
            if not hit:
                problems.append(f'{owner}: missing or nonunique {ref}')
                continue
            passages[ref] = dict(file=file, locator=anchor, line=hit[0], quote=hit[1])
            names.append(ref)
        return ', '.join(names)

    decisions = d.get('records', {})
    for rid in sorted(set(decisions) - set(reg)):
        problems.append('Unknown record '+rid)
    for rid,(line,row) in reg.items():
        values = decisions.get(rid)
        if not isinstance(values,list) or len(values)!=6:
            problems.append(rid+': a decision needs six values')
            values = ['?', '-', 'pending', 'pending', 'No usable decision', '-']
        work, unit, first, final, reason, refs = values
        if work in (None,'','?','-'):
            problems.append(rid+': report identity unresolved')
        else:
            paper_ids.add(work)
        if final not in ('include','exclude','merge','uncertain') or not reason:
            problems.append(rid+': supply disposition and reason')
        if first not in ('advance','exclude','merge','uncertain') or (final=='include' and first!='advance'):
            problems.append(rid+': revisit screening stages')
        if final=='include':
            if not unit or unit in ('-','?'):
                problems.append(rid+': identify the evidence unit')
            else:
                units.setdefault(unit,[]).append(rid)
        records.append(dict(record=rid, work=work, unit=unit, metadata=first, final=final,
                            basis=reason, source=f'{filename}:L{line}', evidence=cite(refs,rid)))
    for uid,rids in units.items():
        values = d.get('units',{}).get(uid)
        if not isinstance(values,list) or len(values)!=4:
            problems.append(uid+': a study needs four values')
            continue
        finding, quality, missing, refs = values
        locators=cite(refs,uid)
        if not (finding and quality and missing and locators):
            problems.append(uid+': missing finding, appraisal, limits or source')
        studies.append(dict(unit=uid, records=', '.join(rids), finding=finding,
                            quality_and_impact=quality, unavailable_or_limits=missing, evidence=locators))
    for uid in sorted(set(d.get('units',{}))-set(units)):
        problems.append(uid+': no included record refers to this unit')
    counts = dict(records=len(reg),distinct_reports=len(paper_ids),
                  metadata=dict(Counter(r['metadata'] for r in records)),
                  final=dict(Counter(r['final'] for r in records)),
                  independent_included_units=len(units))
    unresolved = any(r['final']=='uncertain' for r in records)
    for field in ('question','methods','synthesis','uncertainty','next'):
        if not d.get(field):
            problems.append('Missing '+field)
    results = dict(question=d.get('question'), methods=d.get('methods'), flow=counts, screening=records,
                   studies=studies, synthesis=d.get('synthesis'), next_review=d.get('next'))
    product = dict(case_id=case['case_id'], status='partial' if problems or unresolved else 'complete',
                   results=results, evidence=passages, uncertainty=d.get('uncertainty'),
                   changes=d.get('changes',[]), pending=problems)
    for field,value in d.get('fields',{}).items():
        product.setdefault(field,value)
    contract = case.get('output_contract')
    if isinstance(contract,dict):
        required = contract.get('required_fields') or contract.get('required') or list(contract)
        if isinstance(required,list):
            absent=[k for k in required if isinstance(k,str) and k not in product]
            if absent:
                problems.append('Supply additional required fields: '+', '.join(absent))
                product['status']='partial'

    out.mkdir(exist_ok=True, parents=True)
    (out/'result.json').write_text(json.dumps(product,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if records:
        write_table(out/'screening_log.csv',records)
    if studies:
        write_table(out/'evidence_matrix.csv',studies)
    summary = (f"{len(reg)} register records, {len(paper_ids)} identified reports across all years, "
               f"{len(units)} independent included evidence units.")
    story = ['# '+str(d.get('question','Systematic review')), '',str(d.get('methods','')), '',
             '## Record flow', '',summary, '', *md_table(records),'','## Findings and appraisal','',
             *md_table(studies),'', '## Synthesis', '',str(d.get('synthesis','')),'',
             '## Limits','',str(d.get('uncertainty','')),'','## Next review','',str(d.get('next',''))]
    if problems:
        story += ['','## Pending decisions','']+['- '+note for note in problems]
    (out/'review.md').write_text('\n'.join(story)+'\n',encoding='utf-8')
    print(product['status'],summary,len(passages),'resolved source passages')
    for problem in problems[:12]:
        print(problem)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('draft',nargs='?',type=Path)
    parser.add_argument('--input',type=Path,default=Path('/input'))
    parser.add_argument('--out',type=Path,default=Path('/app/output'))
    args=parser.parse_args()
    try:
        build(load(args.draft) if args.draft else json.load(sys.stdin),args.input.resolve(),args.out)
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
        sys.exit('Check the draft and local source names. '+str(error))
