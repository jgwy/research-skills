"""Rank local evidence for each question with a passage-level BM25 index persisted to SQLite."""
import math
import sqlite3
from collections import Counter
from sources import run,words
def analyze(model,docs,out):
    rows=[(d['id'],loc,text) for d in docs for loc,text in d['units']]
    with sqlite3.connect(out/'passages.sqlite') as db:
        db.execute('CREATE TABLE IF NOT EXISTS passages(id TEXT,locator TEXT,text TEXT,PRIMARY KEY(id,locator))')
        db.execute('DELETE FROM passages')
        db.executemany('INSERT INTO passages VALUES(?,?,?)',rows)
    counts=[Counter(words(x[2])) for x in rows]
    lengths=[sum(c.values()) for c in counts]
    avg=sum(lengths)/max(len(rows),1) or 1
    freq=Counter(t for c in counts for t in c)
    answers=[]
    for q in model['questions']:
        terms=set(words(q['query']))
        ranked=[]
        concepts=q.get("required_concepts",{})
        def covers(text):
            sequence=words(text)
            hits=[]
            for label,aliases in concepts.items():
                for alias in aliases:
                    phrase=words(alias)
                    if phrase and any(sequence[i:i+len(phrase)] == phrase for i in range(len(sequence)-len(phrase)+1)):
                        hits.append(label)
                        break
            return hits

        for (sid,loc,text),cs,n in zip(rows,counts,lengths):
            overlap=terms & cs.keys()
            score=sum(math.log(1+(len(rows)-freq[t]+.5)/(freq[t]+.5))*cs[t]*2.2/(cs[t]+1.2*(.25+.75*n/avg)) for t in overlap)
            if score>0:ranked.append((score,sid,loc,text))
            elif concepts and len(covers(text))==len(concepts):
                ranked.append((0.0,sid,loc,text))
        ranked.sort(key=lambda r:(-r[0],r[1],r[2]))
        complete=[r for r in ranked if len(covers(r[3])) == len(concepts)]
        ranked.sort(key=lambda r: (-len(covers(r[3])), -r[0],r[1],r[2]))
        by_source={}
        for score,sid,loc,text in ranked:
            if sid not in by_source:
                by_source[sid]={'id':sid,'best_locator':loc,'best_bm25':round(score,5),'quote':text,'concepts_found':covers(text)}
        answers.append({'best_per_source':list(by_source.values())[:5],'question':q['id'],'required_concepts':list(concepts),'complete_passages':len(complete),'status':('evidence candidates' if complete else 'partial concept coverage' if ranked and concepts else 'no lexical support'),'passages':[{'id':s,'locator':l,'quote':text,'concepts_found':covers(text),'missing_concepts':[k for k in concepts if k not in covers(text)],'bm25':round(sc,5)} for sc,s,l,text in ranked[:5]]})
    return {'database':'passages.sqlite','questions':answers}
if __name__=="__main__":run(analyze)
