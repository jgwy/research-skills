"""Apply source-anchored editorial actions to a separate native Word document."""
from difflib import SequenceMatcher
import argparse
import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.text.run import Run


def split_run(run, offset):
    if offset == 0 or offset == len(run.text):
        return
    if any(ch.tag not in {qn('w:rPr'), qn('w:t')} for ch in run._r):
        raise ValueError('A field or non-text object crosses the selection boundary.')
    copy = deepcopy(run._r)
    run._r.addnext(copy)
    right = Run(copy, run._parent)
    left_text, right_text = run.text[:offset], run.text[offset:]
    run.text = left_text
    right.text = right_text


def visible_runs(p):
    """Map ordinary text to offsets while keeping fields and hyperlinks read-only."""
    if any(ch.tag in {qn('w:ins'), qn('w:del'), qn('w:fldSimple'), qn('w:sdt')} for ch in p._p):
        raise ValueError('Review structured or tracked paragraphs using their original application.')
    pos, depth = 0, 0
    pieces = []
    for item in p.iter_inner_content():
        is_link = not isinstance(item, Run)
        for run in (item.runs if is_link else [item]):
            field_controls = run._r.xpath('./w:fldChar')
            forbidden = is_link or depth > 0 or bool(field_controls)
            for control in field_controls:
                kind = control.get(qn('w:fldCharType'))
                if kind == 'begin':
                    depth += 1
                elif kind == 'end':
                    depth = max(0, depth-1)
            end = pos + len(run.text)
            pieces.append((run,pos,end,forbidden))
            pos = end
    if ''.join(r.text for r,_,_,_ in pieces) != p.text:
        raise ValueError('Unable to map visible Word text to source positions.')
    return pieces


def select(p, quote):
    if not quote or p.text.count(quote) != 1:
        raise ValueError('Anchor must appear exactly once in the specified paragraph.')
    start = p.text.index(quote)
    stop = start + len(quote)
    for bound in (stop,start):
        for run,lo,hi,forbidden in visible_runs(p):
            if lo < bound < hi:
                if forbidden:
                    raise ValueError('Selection touches a hyperlink or a field.')
                split_run(run,bound-lo)
                break
    selected=[]
    for run,lo,hi,forbidden in visible_runs(p):
        if (lo<stop and hi>start) or (lo==hi and start<lo<stop):
            if forbidden or any(ch.tag not in {qn('w:rPr'),qn('w:t')} for ch in run._r):
                raise ValueError('Protected linked text, fields or inline objects intersect this selection.')
            if hi>lo:
                selected.append(run)
    if ''.join(r.text for r in selected) != quote:
        raise ValueError('Word runs do not reproduce the exact quote.')
    return selected


def replace_runs(runs, replacement):
    """Keep unchanged islands on their original styled runs. Ambiguous substitutions need a smaller anchor."""
    if len({str(r._r.rPr.xml) if r._r.rPr is not None else '' for r in runs})==1:
        runs[0].text=replacement
        for run in runs[1:]:
            run.text=''
        return
    source=''.join(run.text for run in runs)
    owners=[i for i,run in enumerate(runs) for _ in run.text]
    result=['']*len(runs)
    for tag,a,b,c,d in SequenceMatcher(None,source,replacement,autojunk=False).get_opcodes():
        if tag=='equal':
            for j in range(a,b):
                result[owners[j]]+=source[j]
        elif tag=='replace' or tag=='insert':
            touched=set(owners[a:b])
            if a==b:
                touched=set(owners[max(0,a-1):min(len(source),a+1)])
            if len(touched)!=1:
                raise ValueError('Replacement crosses a style boundary ambiguously. Provide smaller anchored edits.')
            result[touched.pop()]+=replacement[c:d]
    for run,text in zip(runs,result):
        run.text=text

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('original',type=Path)
    ap.add_argument('actions',type=Path,help='JSON array of paragraph, quote, id and one of replacement or comment')
    ap.add_argument('output',type=Path)
    args=ap.parse_args()
    if args.original.resolve()==args.output.resolve():
        ap.error('Choose a separate output document.')
    doc=Document(args.original)
    nodes=doc.element.body.xpath('.//w:p')
    edits=json.loads(args.actions.read_text(encoding='utf-8'))
    occupied={}
    for edit in edits:
        index=edit['paragraph']
        if type(index) is not int or index<1 or index>len(nodes):
            raise ValueError(f'Paragraph outside manuscript: {index}')
        if ('replacement' in edit)==('comment' in edit):
            raise ValueError('Specify one action per entry.')
        text=Paragraph(nodes[index-1],doc._body).text
        quote=edit['quote']
        if not quote or text.count(quote)!=1:
            raise ValueError(f"Ambiguous source for {edit['id']}.")
        start=text.index(quote)
        bounds=(start,start+len(quote))
        if any(a<bounds[1] and bounds[0]<b for a,b in occupied.get(index,[])):
            raise ValueError(f"Overlapping actions on paragraph {index}.")
        occupied.setdefault(index,[]).append(bounds)
    # Applying from right to left keeps source spans stable within a paragraph.
    ordered=sorted(edits,key=lambda e:(e['paragraph'],Paragraph(nodes[e['paragraph']-1],doc._body).text.index(e['quote'])),reverse=True)
    for edit in ordered:
        paragraph=Paragraph(nodes[edit['paragraph']-1],doc._body)
        runs=select(paragraph,edit['quote'])
        if 'comment' in edit:
            doc.add_comment(runs,text=f"{edit['id']} — {edit['comment']}",author='Editorial review',initials='ER')
        else:
            replace_runs(runs, edit['replacement'])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=args.output.parent,suffix='.docx',delete=False) as tmp:
        name=tmp.name
    try:
        doc.save(name)
        os.replace(name,args.output)
    finally:
        Path(name).unlink(missing_ok=True)
    print(f'{args.output.name}: {len(edits)} source-anchored actions.')

if __name__=='__main__':
    main()
