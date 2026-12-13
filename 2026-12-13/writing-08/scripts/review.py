"""Evidence anchoring and an exportable, offline terminology review handout."""
import html
import hashlib
import json
import re
import unicodedata
from pathlib import Path


def literal(text):
    return ' '.join(unicodedata.normalize('NFC',str(text or '')).split())


def actual(source_id,excerpt_id,quote,index):
    """Read a quote in its named source; relocate only when one passage uniquely contains it."""
    q=literal(quote)
    ex=index.get((source_id,excerpt_id))
    if ex and q and q in literal(ex.get('quote',ex.get('text',''))):
        return excerpt_id,ex,'verbatim'
    found=[(kid,ex) for (sid,kid),ex in index.items() if sid==source_id and q and q in literal(ex.get('quote',ex.get('text','')))]
    if len(found)==1:
        return found[0][0],found[0][1],'relocated_in_source'
    return excerpt_id,{},'ambiguous_in_source' if found else 'unanchored'


def work_key(source):
    named=source.get("work_id")
    if named:return str(named)
    doi=literal(source.get("doi") or source.get("identifier")).lower()
    doi=re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)","",doi)
    return doi or source.get("source_id") or source.get("id")


def superseded(sources):
    """Explicit editorial relationships only. A translated edition is not a superseding edition."""
    retired={}
    for s in sources:
        key=s.get('source_id',s.get('id'))
        if not key:continue
        prior=s.get('supersedes',[])
        if isinstance(prior,str):prior=[prior]
        for old in prior:retired[old]=key
        if s.get('superseded_by'):retired[key]=s['superseded_by']
        if str(s.get('publication_status','')).lower() in {'retracted','withdrawn','superseded'}:retired.setdefault(key,'')
    return retired


def identical_forms(terms):
    forms={}
    for t in terms:
        for k in ('en','zh'):
            for form in [t.get(k,'')]:
                form=literal(form).casefold()
                if form:forms.setdefault((k,form),[]).append(t)
    return [(form,group) for (lang,form),group in forms.items() if len(group)>1 and
            len({literal(t.get('zh' if lang=='en' else 'en','')).casefold() for t in group})>1]


def requests_for(spec,base,roots,resolve):
    req=spec.get('change_requests',[])
    if isinstance(req,str):
        path=resolve(base,req,roots)
        req=json.loads(path.read_text()) if path else []
    if isinstance(req,dict):req=req.get('change_requests',req.get('requests',req.get('items',[])))
    return [r if isinstance(r,dict) else {'request_id':f'CR-{n:02d}','request':str(r)} for n,r in enumerate(req or [],1)]


def revision_id(t,evidence):
    record=[t,[evidence.get(eid) for eid in t.get("evidence_ids",[])]]
    raw=json.dumps(record,sort_keys=True,ensure_ascii=False,separators=(",",":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def write_handout(out,version,terms,pending,evidence,changes,answers):
    by={r.get('evidence_id'):r for r in evidence}
    def h(v):return html.escape(str(v or ''))
    collisions=identical_forms(terms+pending)
    sense_ids={t['term_id'] for _,group in collisions for t in group}
    cards=[]
    for t in sorted(terms+pending,key=lambda t:(t['status']!='pending' and t['term_id'] not in sense_ids,t['term_id'])):
        tid=t['term_id']
        q=[]
        for eid in t['evidence_ids']:
            e=by.get(eid,{})
            q.append('<li><b>'+h(e.get('source_id'))+' · '+h(e.get('locator'))+'</b> '+h(e.get('source_version'))+
                     '<blockquote>'+h(e.get('quote'))+'</blockquote><small>'+h(e.get('verification'))+' · '+h(e.get('support_type'))+'</small></li>')
        cards.append('<article data-id="'+h(tid)+'" data-revision="'+revision_id(t,by)+'"><h2>'+h(t['zh'])+' / '+h(t['en'])+'</h2><small>'+h(tid)+' · '+h(t['status'])+
                     (' · shared form' if tid in sense_ids else '')+'</small><p>'+h(t['definition'])+'</p><p><b>Usage</b> '+h(t['usage_boundary'])+
                     '</p><p>'+h(t['status_reason'])+'</p><details><summary>Evidence ('+str(len(q))+')</summary><ol>'+''.join(q)+
                     '</ol></details><label>Review <select><option value="">Unreviewed</option><option>Accept</option><option>Revise</option><option>Seek evidence</option></select></label> <input placeholder="Reason or source to inspect" aria-label="Review reason"></article>')
    conflicts=''.join('<li>'+h(f)+': '+', '.join(h(t['term_id'])+' ('+h(t['zh'])+', '+h(t.get('subfield'))+')' for t in group)+'</li>' for f,group in collisions)
    change=''.join('<li>'+h(c['term_id'])+' · '+h(c['action'])+': '+h(c.get('reason'))+'</li>' for c in changes)
    requests=''.join('<li>'+h(r.get('request_id'))+' · '+h(r.get('outcome'))+': '+h(r.get('answer'))+'</li>' for r in answers)
    content='''<!doctype html><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Terminology review</title>
<style>body{max-width:62rem;margin:2rem auto;padding:0 1.2rem;background:#f8f8f2;color:#22302d;font:16px/1.5 system-ui}h1,h2{font-family:Georgia,serif}article{padding:1rem 0;border-bottom:1px solid #bec9c4}article p{margin:.4rem 0}blockquote{margin:.3rem 0;border-left:3px solid #869f91;padding-left:.6rem}input,select,button{font:inherit;padding:.35rem;margin:.4rem 0}small{color:#3c6656}summary{cursor:pointer}</style>'''
    content+='<h1>Terminology review</h1><p id="version" data-version="'+h(version)+'">Library '+h(version)+' · '+str(len(terms))+' collected · '+str(len(pending))+' pending</p>'
    if conflicts:content+='<h2>Shared forms to distinguish</h2><ul>'+conflicts+'</ul>'
    if requests:content+='<h2>Maintenance requests</h2><ul>'+requests+'</ul>'
    if change:content+='<details><summary>Changes in this edition</summary><ul>'+change+'</ul></details>'
    content+='<label>Find a term <input id="search" type="search"></label> <button id="export">Export recorded decisions</button><output id="message"></output>'+''.join(cards)
    content+='''<script>
const cards=[...document.querySelectorAll("article")];
document.querySelector("#search").oninput=e=>cards.forEach(c=>c.hidden=!c.textContent.toLowerCase().includes(e.target.value.toLowerCase()));
document.querySelector("#export").onclick=()=>{const decisions=cards.filter(c=>c.querySelector("select").value).map(c=>({term_id:c.dataset.id,entry_revision:c.dataset.revision,decision:c.querySelector("select").value,reason:c.querySelector("input").value.trim()}));if(!decisions.length){document.querySelector("#message").textContent=" Choose a review decision first.";return}const data={library_version:document.querySelector("#version").dataset.version,decisions};const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=url;a.download="review-decisions.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),500)};
</script>'''
    (out/'review.html').write_text(content,encoding='utf-8')
    return collisions


def reconcile(release,decisions):
    """Keep an independent review receipt separate from the automatic release."""
    current=json.loads((release/'terms.json').read_text())
    pending=json.loads((release/'pending.json').read_text())
    ev={e['evidence_id']:e for e in json.loads((release/'evidence.json').read_text())['evidence']}
    terms={t['term_id']:t for t in current['terms']+pending['terms']}
    review=json.loads(decisions.read_text())
    results=[];seen=set()
    for entry in review.get('decisions',[]):
        tid=entry.get('term_id')
        if tid in seen:raise ValueError(f'Duplicate review decision: {tid}')
        seen.add(tid)
        if (entry.get('decision') not in ('Accept','Revise','Seek evidence') or
                (entry['decision']!='Accept' and not str(entry.get('reason') or '').strip())):
            state='decision needs clarification'
        elif (review.get('library_version')!=current['library_version'] or tid not in terms or
              entry.get('entry_revision')!=revision_id(terms[tid],ev)):
            state='stale; reread current entry and passages'
        else:state='recorded for this entry revision'
        results.append(dict(entry,review_record_status=state))
    return {'library_version':current['library_version'],'decisions':results,
            'note':'Review dispositions are recorded separately from automatic scientific claims.'}


if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser(description='Record a completed offline review against its exact term and evidence revision.')
    for key in ('release','decisions','output'):ap.add_argument(key,type=Path)
    a=ap.parse_args()
    if a.output.exists():ap.error('Choose a new review-log path to retain prior records.')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(reconcile(a.release,a.decisions),ensure_ascii=False,indent=2)+'\n')
