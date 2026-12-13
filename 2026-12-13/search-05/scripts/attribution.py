"""Offer short, source-specific reading cues for claims that literal quotation checks cannot settle."""
from collections import Counter
import re
from source_scan import inside
from study import compact, pdf

WORD=re.compile(r"[A-Za-z]{4,}")
FRACTION=re.compile(r'(?<![.\d])(\d{1,3}(?:\.\d+)?)\s*%')
DISPLAY=re.compile(r'\b(?:which|what|where|whose)\s+(?:specific\s+|particular\s+)?([a-zA-Z]{4,})\b',re.I)
ABSENCE=re.compile(r'\b(?:absent|missing|unreported|unknown|not (?:specified|given|reported|recorded|available|described|clear))\b',re.I)
ATTRIBUTED=re.compile(r'\b(?:authors?|researchers?|investigators?|paper|study|report|article|results?)\s+(?:explicitly\s+)?(?:stat\w*|report\w*|note\w*|show\w*|found|find\w*|identif\w*|indicat\w*|describ\w*)\b',re.I)
STOP=set('that them than this with from study evidence reported reports report data paper authors measurements sensor values column only which similar might some where available higher lower analysis correction error model conditions comparison more most less enough have other first focus among into these their when they should used while within over context explain would observed individual method methods effect estimated results range missing relevant setting authors based between risk uncertainty bias compared assessment measurement group groups measured people several given mean states shown found describe performed reference estimates include reported stating reports instruments'.split())


def text(item):
    if isinstance(item,str):return item
    if isinstance(item,dict):return ' '.join(str(item[k]) for k in ('judgment','judgement','rationale','reason','reasoning','basis','explanation') if isinstance(item.get(k),str))
    return ''


def locate_pages(root,rows):
    out={}
    for r in rows:
        if not isinstance(r,dict):continue
        filename=r.get('file') or r.get('source_file')
        if not filename:
            anchors=r.get('anchors') or []
            if not isinstance(anchors,list):continue
            unique={a.get('file') for a in anchors if isinstance(a,dict) and a.get('file')}
            if len(unique)==1:filename=next(iter(unique))
        if not isinstance(filename,str) or filename in out:continue
        doc=inside(root,filename)
        if not doc or not doc.is_file() or doc.stat().st_size>15_000_000:continue
        if doc.suffix.lower()=='.pdf':
            seq=[compact(t) for t in pdf(doc)[:40]]
        elif doc.suffix.lower() in ('.md','.txt'):
            seq=[compact(doc.read_text(encoding='utf-8-sig',errors='replace')[:750_000])]
        else:continue
        if seq and any(seq):out[filename]=seq
    return out


def review_cues(root,result):
    rows=next((result[k] for k in ('assessments','studies','appraisals','papers') if isinstance(result.get(k),list)),[])
    if not rows or len(rows)>12:return []
    pages=locate_pages(root,rows)
    if not pages:return []
    sets={name:Counter(WORD.findall(' '.join(s).lower())) for name,s in pages.items()}
    recommendations=[]
    for i,row in enumerate(rows):
        if not isinstance(row,dict):continue
        file=row.get('file') or row.get('source_file')
        if not isinstance(file,str) or file not in pages:continue
        body={field:text(item) for field,item in row.items() if field in ('design','evidence','bias','reporting','limitations','quality','interpretation','outcome')}
        other_records=[text(item) for alt in rows if isinstance(alt,dict) and alt is not row for item in alt.values() if isinstance(item,dict)]
        other_vocab=set(WORD.findall(' '.join(other_records).lower()))
        seen=set()
        for field,claim in body.items():
            path=f'{file} / {field}'
            if not claim:continue
            for m in DISPLAY.finditer(claim):
                word=m[1].lower()
                if not ABSENCE.search(claim[max(0,m.start()-125):m.end()+195]):continue
                shared=[(key,part) for key,part in body.items() if key!=field and re.search(r'\b'+re.escape(word)+r'\b',part,re.I)]
                if not shared or not sets[file][word] or word in seen:continue
                key,part=shared[0];seen.add(word)
                recommendations.append({'at':path,'question':f'Does the proposed missing item appear under {key}?','term':word,'other_entry':part[:195]})
            for assertion in re.split(r'(?<=[.!?])\s+',claim):
                issued=ATTRIBUTED.search(assertion)
                if not issued:continue
                snippet=assertion[issued.end():][:165]
                words=set(WORD.findall(snippet.lower()))-STOP
                suggestions=[]
                for w in words&other_vocab:
                    if sets[file][w]:continue
                    hits=[name for name,s in sets.items() if name!=file and s[w]>=2]
                    if len(hits)==1:suggestions.append((w,hits[0]))
                if suggestions:
                    recommendations.append({'at':path,'question':'Which paper actually reports this mechanism? Separate direct findings from an inference based on another source.',
                        'terms_also_in_other_assessment':sorted(suggestions)[:5],'statement':assertion[:190]})
                    break
            for m in FRACTION.finditer(claim):
                val=m[1]
                if val in seen or val in ('0','90','95','99','100'):continue
                matches=[]
                for no,page in enumerate(pages[file],1):
                    for k in FRACTION.finditer(page):
                        if k[1]==val:matches.append((no,page[max(0,k.start()-215):k.end()+36]))
                if len(matches)!=1:continue
                n,source=matches[0]
                names=set(re.findall(r'\b[A-Z][a-z]{3,}\b',source))
                if len(names)<2:continue
                overlap={s for s in names if s in claim}
                if not overlap or not (names-overlap):continue
                recommendations.append({'at':path,'question':'Verify the full subject and denominator before reusing this percentage.','position':n,'source_context':source})
                seen.add(val)
                break
    return recommendations[:6]
