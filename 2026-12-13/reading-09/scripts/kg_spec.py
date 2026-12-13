"""Parse the graph spec (graph.kg.md + graph.kg.partNN.md) written by the agent.

Line formats (fields separated by ' | '; evidence = @REF "verbatim quote", REF = P012 | S2:P012 | full id):
  S1.m1 | Method | <name as written> | alias=a; b | voice=author | @P012 "quote"
  S1.m1 -> S1.o1 | uses | cond=<conditions> | @P013 "quote"            (directed relation)
  S1.f1 -> S2.f2 | contradicts | (I) reason=<why> | @S1:P20 "q1" @S2:P31 "q2"
  merge S1.o1 + S2.o4 | basis=<why same object> | @S1:P10 "q" @S2:P12 "q"
  distinct S1.p1 / S2.p1 | reason=<why different objects>
  related S1.m1 ~ S2.m3 | reason=<shared broader concept, not the same object>
  Q1 | <question> | <query expression>
  - <gap text> | kind=missing|conflict|unclear|not_reported @S1:P13
"""
import re

ENTITY_TYPES = {
    "researcher": "Researcher", "author": "Researcher", "person": "Researcher", "研究者": "Researcher", "作者": "Researcher",
    "organization": "Organization", "institution": "Organization", "机构": "Organization",
    "paper": "Paper", "论文": "Paper",
    "material": "Material", "材料": "Material", "sample": "Sample", "样品": "Sample", "specimen": "Sample",
    "population": "Population", "cohort": "Population", "participants": "Population", "人群": "Population", "样本": "Population",
    "method": "Method", "方法": "Method", "technique": "Method", "approach": "Method", "procedure": "Method",
    "intervention": "Intervention", "干预": "Intervention", "treatment": "Intervention",
    "model": "Model", "模型": "Model", "algorithm": "Model", "算法": "Model",
    "dataset": "Dataset", "数据集": "Dataset", "data": "Dataset",
    "instrument": "Instrument", "tool": "Instrument", "software": "Instrument", "device": "Instrument", "仪器": "Instrument", "工具": "Instrument", "软件": "Instrument",
    "task": "Task", "任务": "Task", "problem": "Task", "question": "Task", "问题": "Task",
    "metric": "Metric", "指标": "Metric", "outcome": "Metric", "结局": "Metric", "measure": "Metric", "variable": "Metric", "变量": "Metric",
    "property": "Property", "属性": "Property", "parameter": "Condition", "condition": "Condition", "条件": "Condition", "参数": "Condition",
    "finding": "Finding", "result": "Finding", "结果": "Finding", "发现": "Finding",
    "conclusion": "Conclusion", "结论": "Conclusion", "claim": "Conclusion",
    "limitation": "Limitation", "局限": "Limitation", "hypothesis": "Hypothesis", "假设": "Hypothesis",
    "concept": "Concept", "概念": "Concept", "theory": "Concept", "phenomenon": "Concept", "现象": "Concept",
}
# instance-level objects: the same words in two papers do not make them the same object
INSTANCE_TYPES = {"Population", "Sample", "Finding", "Conclusion", "Condition", "Limitation", "Hypothesis", "Paper"}
REL_TYPES = {
    "corrects": "corrects", "amends": "corrects", "supersedes": "supersedes", "retracts": "retracts",
    "uses": "uses", "使用": "uses", "applies": "uses", "employs": "uses", "applied_to": "applied_to", "应用于": "applied_to",
    "measures": "measures", "测量": "measures", "assessed_by": "measured_by", "measured_by": "measured_by",
    "evaluated_on": "evaluated_on", "评估于": "evaluated_on", "trained_on": "trained_on", "validated_on": "validated_on", "tested_on": "tested_on",
    "studies": "studies", "研究": "studies", "addresses": "addresses", "针对": "addresses",
    "compares": "compared_with", "compared_with": "compared_with", "比较": "compared_with", "对比": "compared_with",
    "outperforms": "outperforms", "优于": "outperforms", "underperforms": "underperforms", "劣于": "underperforms",
    "increases": "increases", "升高": "increases", "improves": "increases", "提高": "increases", "增加": "increases",
    "decreases": "decreases", "降低": "decreases", "reduces": "decreases", "减少": "decreases",
    "no_effect": "no_effect", "无显著影响": "no_significant_effect", "no_significant_effect": "no_significant_effect",
    "no_significant_difference": "no_significant_difference", "no_detected_association": "no_detected_association",
    "associated_with": "associated_with", "相关": "associated_with", "correlates_with": "associated_with",
    "causes": "causes", "导致": "causes", "affects": "affects", "影响": "affects",
    "supports": "supports", "支持": "supports", "contradicts": "contradicts", "矛盾": "contradicts", "conflicts_with": "contradicts",
    "consistent_with": "consistent_with", "一致": "consistent_with",
    "part_of": "part_of", "属于": "part_of", "component_of": "part_of", "has_part": "has_part", "包含": "has_part",
    "has_property": "has_property", "具有": "has_property", "has_value": "has_property",
    "produces": "produces", "生成": "produces", "yields": "produces", "reports": "reports", "报告": "reports",
    "defines": "defines", "定义": "defines", "depends_on": "depends_on", "依赖": "depends_on",
    "limits": "limits", "限制": "limits", "extends": "extends", "扩展": "extends",
    "derived_from": "derived_from", "来源于": "derived_from", "cites": "cites", "引用": "cites",
    "authored_by": "authored_by", "作者为": "authored_by", "is_a": "is_a", "instance_of": "is_a", "related_to": "related_to",
    "predicts": "predicts", "预测": "predicts", "targets": "targets",
    "input_to": "input_to", "feeds": "input_to", "输入": "input_to", "preprocesses_for": "input_to",
}
EFFECT_RELS = {"increases", "decreases", "no_effect", "no_significant_effect", "no_significant_difference", "no_detected_association", "outperforms", "underperforms", "causes", "affects", "predicts"}
CROSS_OK = {"corrects", "supersedes", "retracts", "compared_with", "consistent_with", "contradicts", "related_to", "extends", "cites", "is_a"}

EV_RE = re.compile(r'@\s*([A-Za-z0-9_.:/\-#\[\],]+)\s*(?:["“「]([^"”」]{1,600})["”」])?')
ID_RE = r"[A-Za-z][A-Za-z0-9_]*\.[A-Za-z0-9_\-]+"


def _split_ev(line):
    """Return (line_without_evidence, [(refs[], quote|None)])."""
    ev = []
    def rep(m):
        refs = [r for r in re.split(r"[,\s]+", m.group(1)) if r]
        ev.append((refs, m.group(2)))
        return " "
    rest = EV_RE.sub(rep, line)
    return rest, ev


def _kv(fields):
    kv, free = {}, []
    for f in fields:
        f = f.strip()
        if not f:
            continue
        m = re.match(r"^\(([FSI])\)\s*(.*)$", f)
        if m:
            kv["basis"] = m.group(1)
            f = m.group(2).strip()
            if not f:
                continue
        m = re.match(r"^([A-Za-z_一-鿿]+)\s*[=:：]\s*(.*)$", f)
        if m and m.group(1).lower() in ("alias", "aliases", "voice", "basis", "cond", "conditions", "condition", "reason",
                                         "basis_note", "note", "kind", "strength", "scope", "value", "unit", "role",
                                         "别名", "条件", "理由", "依据", "basis_text"):
            k = m.group(1).lower()
            k = {"aliases": "alias", "别名": "alias", "conditions": "cond", "condition": "cond", "条件": "cond",
                 "理由": "reason", "依据": "reason"}.get(k, k)
            if k == "basis" and m.group(2).strip() in ("F", "S", "I"):
                kv["basis"] = m.group(2).strip()
            elif k == "basis":
                kv["reason"] = (kv.get("reason", "") + " " + m.group(2)).strip()
            else:
                kv[k] = m.group(2).strip()
        else:
            free.append(f)
    return kv, free


def parse(text):
    spec = {"header": {}, "entities": [], "relations": [], "alignment": [], "queries": [], "gaps": [], "notes": [],
            "confirm": [], "problems": []}
    section = None
    for ln, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("<!--") or line.startswith("```"):
            continue
        h = re.match(r"^#{1,4}\s*(.+)$", line)
        if h:
            name = h.group(1).lower()
            section = next((k for k, keys in (("entities", ("entit", "node", "实体", "节点")), ("relations", ("relation", "edge", "关系", "边")),
                                               ("alignment", ("align", "merge", "对齐", "合并")), ("queries", ("quer", "查询")),
                                               ("gaps", ("gap", "uncertain", "缺口", "不确定")), ("notes", ("note", "change", "记录", "说明")),
                                               ("confirm", ("confirm", "复核", "确认"))) if any(x in name for x in keys)), None)
            continue
        hm = re.match(r"^(title|language|focus|topic|scope)\s*:\s*(.+)$", line, re.I)
        if hm and section is None:
            spec["header"][hm.group(1).lower()] = hm.group(2).strip()
            continue
        body = re.sub(r"^[-*]\s+", "", line)
        rest, ev = _split_ev(body)
        fields = [f.strip() for f in rest.split("|")]
        # --- alignment lines (any section)
        am = re.match(r"^(merge|distinct|related|same|different|合并|不合并|相关)\s+(.+)$", fields[0], re.I)
        if am and (section in (None, "alignment") or am.group(1).lower() in ("merge", "distinct", "related")):
            op = {"same": "merge", "合并": "merge", "different": "distinct", "不合并": "distinct", "相关": "related"}.get(am.group(1).lower(), am.group(1).lower())
            ids = re.findall(ID_RE, am.group(2))
            kv, free = _kv(fields[1:])
            spec["alignment"].append({"op": op, "ids": ids, "line": ln, "ev": ev, "reason": kv.get("reason") or kv.get("basis_text") or " ".join(free),
                                      "label": kv.get("note", ""), "kv": kv})
            continue
        rm = re.match(r"^(" + ID_RE + r")\s*(->|→|<->|<-|~)\s*(" + ID_RE + r")$", fields[0])
        if rm:
            a, arrow, b = rm.group(1), rm.group(2), rm.group(3)
            if arrow == "<-":
                a, b = b, a
            rtype_raw = fields[1] if len(fields) > 1 else ""
            kv, free = _kv(fields[2:])
            rt = REL_TYPES.get(rtype_raw.strip().lower().replace(" ", "_"), None)
            spec["relations"].append({"src": a, "dst": b, "type": rt or rtype_raw.strip(), "type_ok": bool(rt),
                                      "sym": arrow in ("<->", "~"), "line": ln, "ev": ev, "kv": kv, "free": free})
            continue
        qm = re.match(r"^(Q\d+)\s*$", fields[0], re.I)
        if qm or (section == "queries" and len(fields) >= 2):
            qid = qm.group(1).upper() if qm else "Q%d" % (len(spec["queries"]) + 1)
            q = fields[1] if qm else fields[0]
            expr = (fields[2] if qm else fields[1]) if len(fields) > (2 if qm else 1) else ""
            spec["queries"].append({"id": qid, "question": q.strip(), "expr": expr.strip(), "line": ln})
            continue
        em = re.match(r"^(" + ID_RE + r")$", fields[0])
        if em and len(fields) >= 3 and section in (None, "entities"):
            kv, free = _kv(fields[3:])
            spec["entities"].append({"id": em.group(1), "type_raw": fields[1], "type": ENTITY_TYPES.get(fields[1].strip().lower(), None),
                                     "name": fields[2].strip(), "kv": kv, "free": free, "ev": ev, "line": ln})
            continue
        if section in ("gaps", "notes", "confirm"):
            kv, free = _kv(fields[1:])
            spec[section].append({"text": fields[0], "kind": kv.get("kind", ""), "ev": ev, "line": ln, "kv": kv})
            continue
        spec["problems"].append("line %d not understood (section %s): %s" % (ln, section, line[:120]))
    return spec
