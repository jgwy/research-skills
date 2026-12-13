"""Fit native slide titles using glyph extents in the actual rendered PDF."""
import argparse
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unicodedata
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.util import Pt

EMU_PER_POINT=12700
GAP=6.0


def normalize(text):
    return ''.join(unicodedata.normalize('NFKC',text).replace('\u00ad','').split()).casefold()


def pdf_pages(path):
    xml = subprocess.run(['pdftohtml','-q','-xml','-i','-hidden','-zoom','1','-stdout',str(path)],
                         check=True,capture_output=True,timeout=30).stdout
    root=ET.fromstring(xml)
    fonts={}
    pages=[]
    for page in root.findall('page'):
        for font in page.findall('fontspec'):
            fonts[font.get('id')]=float(font.get('size'))
        lines=[]
        for node in page.findall('text'):
            x,y,w,h=(float(node.get(k)) for k in ('left','top','width','height'))
            text=''.join(node.itertext())
            if normalize(text):
                lines.append(dict(text=text,box=(x,y,x+w,y+h),size=fonts.get(node.get('font'),h*.8)))
        pages.append((float(page.get('width')),float(page.get('height')),lines))
    return pages


def title_shape(slide):
    sh=slide.shapes.title
    if sh is not None and sh.text.strip():return sh
    matches=[sh for sh in slide.shapes if sh.has_text_frame and sh.text.strip() and
             any(t in sh.name.casefold() for t in ('title','headline','heading','主标题','标题'))]
    return matches[0] if len(matches)==1 else None


def locate(text,lines,top):
    """Match one complete title across consecutive PDF drawing operations."""
    goal=normalize(text)
    matches=[]
    for i,first in enumerate(lines):
        if not goal.startswith(normalize(first['text'])):continue
        buf=''
        for j in range(i,len(lines)):
            buf+=normalize(lines[j]['text'])
            if buf==goal:
                matches.append((abs(first['box'][1]-top),list(range(i,j+1))))
                break
            if not goal.startswith(buf):break
    return min(matches)[1] if matches else []


def overlap_x(a,b):
    return min(a[2],b[2])-max(a[0],b[0])>1


def assess(prs,pdf):
    pages=pdf_pages(pdf)
    if len(pages)!=len(prs.slides):raise ValueError('PDF and presentation slide counts differ')
    entries=[]
    for number,(slide,(pw,ph,lines)) in enumerate(zip(prs.slides,pages),1):
        title=title_shape(slide)
        if title is None:continue
        sx=pw/prs.slide_width;sy=ph/prs.slide_height
        left,top=float(title.left)*sx,float(title.top)*sy
        ids=locate(title.text,lines,top)
        if not ids:
            entries.append(dict(slide=number,title=title.text,state='unlocated',reason='Complete title missing from rendered text layer'))
            continue
        target_lines=[lines[i] for i in ids]
        box=(min(row['box'][0] for row in target_lines),min(row['box'][1] for row in target_lines),
             max(row['box'][2] for row in target_lines),max(row['box'][3] for row in target_lines))
        blockers=[]
        for sh in slide.shapes:
            if sh.shape_id==title.shape_id:continue
            # Text uses rendered glyphs. Framed plots, tables and photos can be obscured
            # in a region with no textual labels, so use the original artwork bounds.
            if not (sh.has_chart or sh.has_table or sh.shape_type in (11,13)):continue
            b=(sh.left*sx,sh.top*sy,(sh.left+sh.width)*sx,(sh.top+sh.height)*sy)
            if b[1]>top+2 and overlap_x(box,b):
                blockers.append((b[1],sh.name))
        for i,row in enumerate(lines):
            if i in ids:continue
            b=row['box']
            if b[1]>box[1]+2 and overlap_x(box,b):
                blockers.append((b[1],'body/figure text'))
        bottom,nearest=min(blockers,default=(ph,'page edge'))
        clearance=bottom-box[3]
        edge=box[0]<-1 or box[1]<-1 or box[2]>pw+1 or box[3]>ph+1
        entries.append(dict(slide=number,title=title.text,state='collision' if edge or clearance<GAP else 'clear',
                            font_pt=max(row['size'] for row in target_lines),rendered_lines=len(set(round(row['box'][1]) for row in target_lines)),
                            glyph_box=[round(v,2) for v in box],content_top=round(bottom,2),gap_pt=round(clearance,2),
                            obstacle=nearest,off_page=edge))
    return entries


def render(ppt,pdf):
    binary=shutil.which('soffice') or shutil.which('libreoffice')
    if not binary:raise RuntimeError('LibreOffice unavailable')
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/'render';dest.mkdir()
        profile=(Path(tmp)/'profile').as_uri()
        cp=subprocess.run([binary,'-env:UserInstallation='+profile,'--headless','--convert-to','pdf',
                           '--outdir',str(dest),str(ppt.resolve())],capture_output=True,text=True,timeout=45)
        result=dest/(ppt.stem+'.pdf')
        if cp.returncode or not result.exists():raise RuntimeError(cp.stderr[-400:] or 'No rendered PDF')
        shutil.copyfile(result,pdf)


def adjust(title,size):
    frame=title.text_frame
    frame.vertical_anchor=MSO_ANCHOR.TOP
    frame.word_wrap=True
    frame.auto_size=MSO_AUTO_SIZE.NONE
    for para in frame.paragraphs:
        para.font.size=Pt(size)
        for run in para.runs:run.font.size=Pt(size)


def fit(ppt,pdf,*,already_rendered=False,short_titles=None,editable_slides=None):
    short_titles=short_titles or {}
    prs=Presentation(ppt)
    if not already_rendered:render(ppt,pdf)
    before=assess(prs,pdf)
    current=before
    actions=[]
    for attempt in range(4):
        changed=False
        for row in current:
            if row['state']!='collision' or (editable_slides is not None and row['slide'] not in editable_slides):continue
            slide=prs.slides[row['slide']-1];title=title_shape(slide);font=row['font_pt']
            shortened=short_titles.get(row['slide'])
            if shortened and shortened!=title.text and attempt>=1:
                # Only an editor-supplied equivalent is eligible. Keep the slide's
                # first native title run and its formatting.
                paragraphs=title.text_frame.paragraphs
                first=paragraphs[0].runs[0] if paragraphs[0].runs else paragraphs[0].add_run()
                for p in paragraphs:
                    for run in p.runs:run.text=''
                first.text=shortened
                for p in paragraphs[1:]:p._p.getparent().remove(p._p)
                actions.append({'slide':row['slide'],'action':'editor-supplied shorter title'})
                changed=True
                continue
            # Rewrapping often removes one full line. Limit the first reduction
            # and measure again rather than shrinking to an estimated tiny size.
            floor=min(22,font)
            next_size=max(floor,math.floor(min(font-2,font*.84)/2)*2)
            if next_size>=font-.1:continue
            adjust(title,next_size)
            actions.append({'slide':row['slide'],'action':'size only','from_pt':font,'to_pt':next_size})
            changed=True
        if not changed:break
        prs.save(ppt);render(ppt,pdf);current=assess(prs,pdf)
        if all(x['state']=='clear' for x in current):break
    return {'before':before,'corrections':actions,'after':current,'minimum_gap_pt':GAP,
            'outcome':'clear' if current and all(x['state']=='clear' for x in current) else 'review'}


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ('input','output','pdf','report'):ap.add_argument(arg,type=Path)
    ap.add_argument("--original-pdf",type=Path,help="Exact PDF exported from input presentation")
    args=ap.parse_args()
    if args.input.resolve()==args.output.resolve():ap.error('Choose a separate editable output')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(args.input,args.output)
    if args.original_pdf:
        shutil.copyfile(args.original_pdf,args.pdf)
    report=fit(args.output,args.pdf,already_rendered=bool(args.original_pdf))
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(report['outcome'],len(report['corrections']),'title adjustments')
