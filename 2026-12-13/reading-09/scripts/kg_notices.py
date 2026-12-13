"""Represent declared version links using the notice's own text and its target DOI."""
import re

NOTICE_HEADING = re.compile(
    r"^\s*(?:(?:publisher|author)(?:'s)?\s+)?(?:correction|erratum|corrigendum)\b|^\s*(?:作者|出版商)?(?:更正|勘误)",
    re.I,
)
AMENDS = re.compile(r'\b(?:correct(?:s|ed|ion)|amends?|erratum|corrigendum)\b|更正|勘误|修订', re.I)


def normalize_doi(raw):
    return re.sub(r'^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)', '', str(raw).strip(), flags=re.I).casefold()


def add_notices(checked, sources, registry):
    """An explicit correction linked to one target augments the graph without changing historical findings."""
    for notice in sources:
        if not NOTICE_HEADING.search(str(notice.get('title') or '')):
            continue
        actor=notice['alias']
        matches=[]
        for paper in sources:
            doi=normalize_doi(paper.get('doi') or '')
            if not doi or paper['alias']==actor:
                continue
            reference=re.compile(r'(?<![a-z0-9])'+re.escape(doi)+r'(?![a-z0-9_/-]|\.[a-z0-9])',re.I)
            for paragraph,text in registry.source_text(actor):
                if reference.search(text) and AMENDS.search(text):
                    matches.append((paper,paragraph,text))
                    break
        if len(matches)!=1:
            if matches:
                checked.add('WARN',actor,'Several candidate correction targets; review the notice and select explicitly.')
            continue
        paper,paragraph,text=matches[0]
        target=paper['alias']
        src=actor+'.paper'
        dst=target+'.paper'
        if src not in checked.ents or dst not in checked.ents:
            continue
        if any(e['type']=='corrects' and e['src']==src and e['dst']==dst for e in checked.rels):
            continue
        checked.rels.append({
            'id':'notice-'+actor+'-'+target,'src':src,'dst':dst,'type':'corrects',
            'symmetric':False,'cond':'Scope limited to the correction cited in the notice.',
            'source':actor+'+'+target,'basis':'F','voice':'author','strength':'explicit-notice',
            'reason':'The correction text references the target publication DOI.',
            'cross_paper':True,'note':'Review the named field before transferring any corrected value.',
            'evidence':[{'source':actor,'source_id':notice['source_id'],'paragraph_id':paragraph,
                         'quote':text,'match':'exact'},
                        {'source':target,'source_id':paper['source_id'],'paragraph_id':'corpus-manifest',
                         'quote':paper['doi'],'match':'manifest'}],
        })
