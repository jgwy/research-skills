"""Audit study attribution, element-wise prior coverage and explicit case constraints."""
import re


def resolve(case, basis):
    key = str(basis or '').strip()
    key = re.sub(r'^(?:/input/)?case\.json(?:[\s:#]+|\.)?', '', key)
    if key.startswith('/'):
        tokens = [p.replace('~1','/').replace('~0','~') for p in key[1:].split('/')]
    else:
        key = key.removeprefix('$').lstrip('.')
        if key in case and case[key] not in (None,""):
            return case[key]
        tokens = re.sub(r'\[(\d+)\]',r'.\1',key).split('.')
    node = case
    for part in tokens:
        if isinstance(node,dict) and part in node:
            node = node[part]
        elif isinstance(node,list) and part.isdigit() and int(part)<len(node):
            node = node[int(part)]
        else:
            raise KeyError(basis)
    if node is None or node == '':
        raise KeyError(basis)
    return node


def review(case, profile, evidence, eligible_evidence, normalize, id_list, issues):
    """Presence is checked mechanically. Entailment requires a separate source reading."""
    def error(name, label, detail):
        issues.append({'where':name,'check':label,'severity':'error','problem':detail})

    def sources(ids):
        return {evidence[k]['source'] for k in id_list(ids) if k in eligible_evidence}

    for row in profile.get('comparison') or []:
        own = normalize(row.get('source'))
        located = sources(row.get('evidence'))
        if located and own not in located:
            error(str(own),'comparison_attribution','No verified evidence from this comparison row’s named work.')
            row['review_status']='source mismatch'
    for item in profile.get('innovations') or []:
        if item.get('verdict') not in ('covered','partially_covered'):
            continue
        closest={normalize(i) for i in id_list(item.get('closest'))}
        linked=sources(item.get('evidence'))
        concerns=[]
        if not linked & closest:
            concerns.append('No usable evidence links this verdict to the named closest work.')
        features=item.get('features',[])
        if isinstance(features,list) and features:
            links=[]
            for f in features:
                if not isinstance(f,dict):
                    concerns.append('Supply each feature with its own evidence IDs.')
                    continue
                matching=sources(f.get('evidence')) & linked & closest
                links.append(matching)
                f['supported_by']=sorted(matching)
            common=set.intersection(*links) if links else set()
            item['single_study_matches']=sorted(common)
            if item.get('verdict')=='covered' and not common:
                concerns.append('No single eligible cited work supports the entire combination. Separate partial overlaps from a demonstrated combination.')
        if concerns:
            item['proposed_verdict']=item['verdict']
            item['verdict']='cannot_determine'
            error(str(item.get('id')),'prior_scope',' '.join(concerns))
    unresolved=[]
    for row in profile.get('feasibility') or []:
        status=row.get('status')
        problem=None
        if status=='case_constraint':
            try:
                field=resolve(case,row.get('basis'))
                if 'case_value' in row and field!=row['case_value']:
                    problem='Stated constraint differs from the cited original field.'
                else:
                    row['case_check']='located'
            except KeyError:
                problem='Missing case field. Specify the exact input path or mark the premise as an assumption.'
        if status=='sourced' and not sources(row.get('evidence')):
            problem='No verified evidence in the eligible corpus supports this prerequisite.'
        if problem:
            name=str(row.get('premise','unspecified prerequisite'))
            row['proposed_status']=status
            row['status']='unknown'
            row['case_check']=problem
            unresolved.append(name)
            error(name,'feasibility_basis',problem)
    decision=profile.get('verdict')
    if unresolved and isinstance(decision,dict) and decision.get('decision')=='go':
        decision['proposed_decision']='go'
        decision['decision']='go_with_conditions'
        notes=decision.get('conditions') or []
        if not isinstance(notes,list):
            notes=[str(notes)]
        decision['conditions']=notes+['Resolve the evidence for this prerequisite: '+x for x in unresolved]
