"""Resolve explicit design rules and common descriptive-statistics wording."""
import re


def id_columns(design, names, header):
    chosen = next((design[n] for n in names if n in design), None)
    if chosen is None:
        return None
    columns = [chosen] if isinstance(chosen,str) else chosen
    if not isinstance(columns,list) or not columns or len(set(columns)) != len(columns):
        raise ValueError("The independent identifier requires distinct named columns.")
    missing = [c for c in columns if c not in header]
    if missing:
        raise ValueError(f"Missing identity columns: {missing}")
    return columns


def filter_values(design, header, permitted):
    filters=(design.get("include_values",design.get("keep_values",{})) if permitted
             else design.get("exclude_values",design.get("drop_values",{})))
    if isinstance(filters,dict) and filters:
        rules={}
        for col, values in filters.items():
            if col not in header:
                raise ValueError(f"Missing eligibility column: {col}")
            values=values if isinstance(values,list) else [values]
            rules[col]={str(v).strip().casefold() for v in values}
        return rules
    validity=design.get("validity","")
    if isinstance(validity,dict):
        col=validity.get("column")
        values=(validity.get("values",validity.get("accepted_values")) if permitted else validity.get("excluded_values"))
        if col and values is not None:
            key="include_values" if permitted else "exclude_values"
            return filter_values({key:{col:values}},header,permitted)
    if isinstance(validity,str):
        action=(r"keep|retain|include|accept|use|select" if permitted else r"drop|exclude|reject|omit|discard")
        m=re.search(r"\b(?:"+action+r")\b[^.;]{0,50}?\b(?:marked|flagged|labelled|labeled)\s+['\"]?([\w-]+)",validity,re.I)
        if m:
            possible=[c for c in header if c.casefold() in {"qc","quality","status","flag","quality_flag","qc_status"}]
            if len(possible)!=1:raise ValueError("Specify the eligibility column and values explicitly.")
            return {possible[0]:{m[1].casefold()}}
    return {}


def stat_settings(design):
    raw=design.get("aggregation",design.get("technical_aggregation",design.get("replicate_aggregation",
          design.get("technical_replicate_aggregation",design.get("technical_aggregate",design.get("within_unit",design.get("aggregate","mean")))))))
    agg=str(raw).strip().casefold()
    if "median" in agg:agg="median"
    elif re.search(r"mean|averag",agg):agg="mean"
    else:raise ValueError(f"Unsupported technical aggregation: {raw}")
    return agg


def error_settings(err,level):
    spec=str(err).strip().casefold()
    compact=re.sub(r"[^a-z0-9]","",spec)
    if re.search(r"confidence interval|\bci\b",spec) or compact in {"ci95","95ci","95confidenceinterval","tci","95tci","confidenceinterval"}:
        m=re.search(r"(\d+(?:\.\d+)?)\s*%",spec)
        if m:level=float(m[1])/100
        return "ci",level
    if re.search(r"standard error|\bsem\b|\bstderr\b|standard deviation.{0,80}(?:sqrt|square root)",spec) or compact in {"se","standarderrorofthemean","standarderror"}:return "sem",level
    if re.search(r"standard deviation|\bsd\b",spec) or compact in {"std","stdev","standarddeviation"}:return "sd",level
    raise ValueError(f"Unsupported uncertainty rule: {err}")


def artwork(design,value):
    style=design.get("artwork",{})
    settings=dict(style) if isinstance(style,dict) else {}
    txt=style if isinstance(style,str) else ""
    for sentence in re.split(r"(?<=[.!?])\s+",txt):
        col=re.search(r"#[0-9a-fA-F]{6}\b",sentence)
        if col:
            if re.search(r"circle|dots?|point marker",sentence,re.I):settings.setdefault("point_color",col[0])
            if re.search(r"join|connect|pair.{0,20}line",sentence,re.I):settings.setdefault("line_color",col[0])
            if re.search(r"diamond|error bar|summary marker",sentence,re.I):settings.setdefault("summary_color",col[0])
    yy=re.search(r"(?:axis|range)\s+from\s+([.\deE+-]+)\s+to\s+([.\deE+-]+)",txt,re.I)
    if yy:settings.setdefault("ylim",[float(yy[1]),float(yy[2])])
    if "ylim" in design:settings["ylim"]=design["ylim"]
    axis=re.search(r"(?:title|label)\s+(?:the\s+)?(?:y[- ]?)?axis\s+([^.;]+)",txt,re.I)
    ylabel=next((design[k] for k in ("ylabel","y_label","value_label") if k in design),None)
    settings.setdefault("ylabel",ylabel or (axis[1].strip(' "\'') if axis else value))
    if re.search(r"(?:without|no) jitter",txt,re.I):settings["jitter"]=False
    return settings
