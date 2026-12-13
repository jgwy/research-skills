"""Query the exported JSON-LD named graphs without an additional RDF library."""
import argparse
import json
from pathlib import Path
NP='http://www.nanopub.org/nschema#'
PROV='http://www.w3.org/ns/prov#'
DCT='http://purl.org/dc/terms/'
NPX='http://purl.org/nanopub/temp/npkit/terms/'
def values(node,pred,key):
    return list(dict.fromkeys(v[key] for v in node.get(pred,[]) if isinstance(v,dict) and key in v))
def query(obj,identifier=None):
    graphs={g['@id']:{x['@id']:x for x in g.get('@graph',[]) if '@id' in x} for g in obj['@graph']}
    records=[]
    for name,nodes in graphs.items():
        for pub in nodes.values():
            if NP+'Nanopublication' not in pub.get('@type',[]):continue
            ids=values(pub,DCT+'identifier','@value')
            if identifier and identifier not in ids:continue
            for assertion in values(pub,NP+'hasAssertion','@id'):
                for pg in values(pub,NP+'hasProvenance','@id'):
                    prov=graphs.get(pg,{});meta=prov.get(assertion,{})
                    citations=[]
                    for evid in values(meta,PROV+'wasDerivedFrom','@id'):
                        e=prov.get(evid,{})
                        citations.append({'paragraph':values(e,NPX+'paragraphId','@value'),'quote':values(e,PROV+'value','@value'),
                                          'start':values(e,NPX+'charStart','@value'),'end':values(e,NPX+'charEnd','@value')})
                    records.append({'identifier':ids,'publication':pub['@id'],'assertion_graph':assertion,
                                    'statements':values(meta,NPX+'statement','@value'),'evidence':citations})
    return records
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('file',type=Path);ap.add_argument('--id');args=ap.parse_args()
    print(json.dumps(query(json.loads(args.file.read_text(encoding='utf-8')),args.id),ensure_ascii=False,indent=2))
