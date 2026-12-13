"""Read the source's declared CSV mapping, quantity conventions and figure constraints."""
import re

def choose(d,*ks):
    return next((d[k] for k in ks if k in d and d[k] is not None),None)

def word_unit(u):
    if not u:return u
    t=str(u).casefold().replace('microampere','µA').replace('milliampere','mA').replace('ampere','A')
    t=re.sub(r'\s*[- ]?hours?\b','h',t)
    for a,b in [('millivolts','mV'),('millivolt','mV'),('volts','V'),('volt','V'),(' per gram','/g'),(' per kilogram','/kg')]:t=t.replace(a,b)
    return t

def branch(x):
    s=str(x or '').lower().strip()
    if re.search(r'discharge|dchg|放电|\bqd\b',s):return 'discharge'
    if re.search(r'charge|chg|充电|\bqc\b',s):return 'charge'
    if re.search(r'rest|idle|ocv|pause|静置|搁置',s):return 'rest'
    return x

def tick_list(s,axis):
    if not isinstance(s,str):return None
    m=re.search(r'\b'+axis+r'(?:[- ]axis)?\s+ticks?\s*(?:at|=|:)?\s*((?:[-+−]?\d+(?:\.\d+)?\s*[,;]?\s*)+)',s,re.I)
    return [float(x.replace('−','-')) for x in re.findall(r'[-+−]?\d+(?:\.\d+)?',m[1])] if m else None

def normalize(raw):
    s=dict(raw);cols=dict(choose(s,'columns','column_map') or {})
    aliases={
       'cycle':['cycle_id','cycle_number'], 'branch':['phase','phase_code','direction','branch_column'],
       'step_id':['block','segment','block_id','segment_id','step_index'], 'capacity':['capacity_counter','counter','cumulative_capacity','capacity_reading'],
       'voltage':['potential','potential_mV','voltage_reading'], 'time':['time_seconds','time_s','acquisition_time'],
       'complete':['phase_status','endpoint_status','status'], 'record_id':['record','row_id','row'],
       'sequence':['sort_acquisition_by','sequence_number','acquisition_order','order','sort_by']}
    for name,keys in aliases.items():
        if name not in cols and (v:=choose(cols,*keys)) is not None:cols[name]=v
    s['columns']=cols
    rawmap=choose(s,'step_map','phase_codes','branch_map','phase_map') or {}
    s['step_map']={k:branch(v.get('meaning',v.get('phase','')) if isinstance(v,dict) else v) for k,v in rawmap.items()}
    for target,keys in [('capacity_unit',['counter_unit','capacity_units']),('voltage_unit',['potential_unit','voltage_units'])]:
        if target in s:s[target]=word_unit(s[target])
        elif (v:=choose(s,*keys)) is not None:s[target]=word_unit(v)
    convention=choose(s,'counter_semantics','capacity_semantics') or ''
    if isinstance(convention,dict):convention=' '.join(str(k)+' '+str(v) for k,v in convention.items())
    reset=bool(re.search(r'reset|within each|per[- ](?:block|step|segment)|每段|工步',convention,re.I))
    if reset:s.setdefault('capacity_mode','step')
    if reset and re.search(r'first|initial|non.?zero|offset|起始|起点|首',convention,re.I):
        s.setdefault('counter_origin','first_sample')
    val=choose(s,'retention','retention_definition')
    if isinstance(val,dict):
        s.setdefault('retention_reference_cycle',choose(val,'reference_cycle','cycle','reference'));s.setdefault('retention_branch',branch(choose(val,'branch','quantity') or 'discharge'))
    elif isinstance(val,str):
        cy=re.search(r'(?:cycle\s*[:#=]?\s*|循环\s*)(\d+)',val.rsplit('/',1)[-1],re.I)
        if cy:s.setdefault('retention_reference_cycle',int(cy[1]))
        if re.search(r'charge|放电|充电',val,re.I):s.setdefault('retention_branch',branch(val.split('/')[0]))
    eff=choose(s,'efficiency','efficiency_definition','ce_definition','ce_convention')
    if isinstance(eff,dict):eff=str(choose(eff,'numerator','top') or '')+'/'+str(choose(eff,'denominator','bottom') or '')
    if isinstance(eff,str):
        m=re.search(r'(discharge|charge|qc|qd|放电|充电)\b[^/;]{0,60}?\s*(?:/|divided by|over)\s*(?:complete\s+|specific\s+|the\s+)*(discharge|charge|qc|qd|放电|充电)\b',eff,re.I)
        if m:s['ce_convention']=branch(m[1])+'/'+branch(m[2])
        elif 'efficiency' in s and 'ce_convention' not in s:s['ce_convention']=eff
    if 'voltage_curves' in s:s.setdefault('profile_cycles',s['voltage_curves'])
    fig=s.get('figure',{})
    if isinstance(fig,dict):
        for k in ['width_mm','height_mm']:
            if k in fig:s.setdefault(k,fig[k])
        l=fig.get('left');r=fig.get('right')
        if l is not None and r is not None:
            desc=str(r).lower()
            perc=bool(re.search('percent|retention|efficien|保持率|效率',desc) or 'right_colors' in fig and {'efficiency','retention'}<=set(fig['right_colors']))
            if perc:s.setdefault('panels',['profiles','percentages'])
            for p,content in [('profiles',l),('percentages',r)]:
                for ax in ('x','y'):
                    v=choose(content,ax+'_ticks',ax+'ticks') if isinstance(content,dict) else tick_list(content,ax)
                    if v:s[p+'_'+ax+'ticks']=v
        s.setdefault('branch_colors',fig.get('left_colors',{}))
        s.setdefault('metric_colors',fig.get('right_colors',{}))
    return s
