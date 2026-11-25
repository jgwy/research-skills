"""casecontract: shape-tolerant reading of /input/case.json (stdlib only; shared by the writing kits).

contract_fields(case)  -> ordered list of (field_name, description) from output_contract in any common shape:
    dict {field: desc}; JSON schema {"type", "required", "properties"}; list of strings; list of dicts with
    name|key|field|id; a comma / semicolon / newline separated string (or a JSON string of any of these);
    the contract may sit under output_contract | outputContract | expected_output | expectedOutput | outputs |
    required_outputs | requiredOutputs | output_fields, at the top level or one level down (e.g. case["task"]).
case_id_info(case)     -> (value, key): the case id with its original type, from case_id | caseId | caseID | id
    (top level first, then one level down); key is the spelling found (None if absent).
id_aliases(fields)     -> the contract's own spellings of the id field (e.g. "caseId") that must carry the id too.
target_lang(text)      -> "en" | "zh": an explicit request for the deliverable's language wins over the language of a
    boilerplate clause; otherwise the language of the non-boilerplate part of the instruction.
"""
import json
import re

CONTRACT_KEYS = ("output_contract", "outputContract", "expected_output", "expectedOutput", "outputs",
                 "required_outputs", "requiredOutputs", "output_fields", "outputFields")
ID_KEYS = ("case_id", "caseId", "caseID", "CaseId", "id")
NAME_KEYS = ("name", "key", "field", "id", "title")
DESC_KEYS = ("description", "desc", "requirement", "rule", "note", "type")


def _is_id(name):
    return re.sub(r"[^a-z]", "", str(name).lower()) in ("caseid", "id")


def _find_raw(case):
    if not isinstance(case, dict):
        return None
    for k in CONTRACT_KEYS:
        if k in case and case[k] not in (None, "", [], {}):
            return case[k]
    for v in case.values():
        if isinstance(v, dict):
            for k in CONTRACT_KEYS:
                if k in v and v[k] not in (None, "", [], {}):
                    return v[k]
    return None


def _from_any(oc):
    out = []
    if isinstance(oc, str):
        s = oc.strip()
        if s[:1] in "[{":
            try:
                return _from_any(json.loads(s))
            except ValueError:
                pass
        for part in re.split(r"[,;\n，；、]+", s):
            part = part.strip().strip("-*• ").strip()
            if not part:
                continue
            m = re.match(r"^([A-Za-z_][\w.\-]*)\s*[:：=(（]\s*(.*?)[)）]?$", part)
            out.append((m.group(1), m.group(2)) if m else (part, ""))
        return out
    if isinstance(oc, dict):
        props = oc.get("properties")
        if isinstance(props, dict) and ("type" in oc or "required" in oc or "$schema" in oc):
            names = list(props) + [r for r in (oc.get("required") or []) if isinstance(r, str) and r not in props]
            for n in names:
                p = props.get(n) if isinstance(props.get(n), dict) else {}
                out.append((n, str(p.get("description") or p.get("type") or "")))
            return out
        for k, v in oc.items():
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            out.append((str(k), "" if v is None else str(v)))
        return out
    if isinstance(oc, (list, tuple)):
        for it in oc:
            if isinstance(it, str):
                out += _from_any(it) if re.search(r"[,;\n，；]", it) else [(it.strip(), "")]
            elif isinstance(it, dict):
                name = next((it[k] for k in NAME_KEYS if isinstance(it.get(k), str) and it.get(k).strip()), None)
                if name is None and len(it) == 1:
                    name, val = next(iter(it.items()))
                    out.append((str(name), "" if val is None else str(val)))
                    continue
                if name is None:
                    continue
                desc = next((str(it[k]) for k in DESC_KEYS if it.get(k) not in (None, "")), "")
                out.append((name.strip(), desc))
        return out
    return out


def contract_fields(case):
    seen, res = set(), []
    for name, desc in _from_any(_find_raw(case)):
        if name and name not in seen:
            seen.add(name)
            res.append((name, desc))
    return res


def contract_dict(case):
    """The contract as {field: description}, whatever its input shape (for printing and for result builders)."""
    return {n: d for n, d in contract_fields(case)}


def case_id_info(case):
    if not isinstance(case, dict):
        return None, None
    for k in ID_KEYS:
        if k in case and case[k] not in (None, ""):
            return case[k], k
    for v in case.values():
        if isinstance(v, dict):
            for k in ID_KEYS[:4]:
                if k in v and v[k] not in (None, ""):
                    return v[k], k
    return None, None


def id_aliases(fields):
    return [n for n, _ in fields if _is_id(n) and n != "case_id"]


_NOT_REQ = r"(?!(?:的)?(?:术语|摘要|关键词|对照|标题|题名|名称|缩写|文献|资料|参考|原文|来源|单词|字母|缩略|名词|词汇|引文|期刊名|刊名))"
# a request verb must start a phrase: not the tail of another word (引用英文文献 contains 用英文)
_VERB = r"(?<![一-鿿])(?:用|以)|请用|请以|改用|使用|采用|撰写|写作?|写成|写一[段篇份]|给出|输出|改写为|译为|翻译为|翻译成|提交|交付|请撰写|请写"
_EN_REQ = re.compile(
    r"\b(?:in|into|to)\s+English\b|\b(?:an?|the)\s+English\b|\bEnglish[\s\-]+(?:language|version|text|introduction|"
    r"paragraph|manuscript|abstract|draft|section|summary|evidence|related|review|background|report|prose|"
    r"translation|article|paper|journal|reader|audience|output|deliverable|polish)|(?:^|[\s(（\[])\(?\s*English\s*[,，)）:]|"
    r"\bEnglish\s*[,;:]|(?:" + _VERB + r")\s*英文" + _NOT_REQ + r"|"
    r"(?<!引用)(?<!参考)(?<!阅读)英文(?:学术|润色|撰写|写作|成稿|版本|段落|稿件?|引言|正文|全文|小节|章节)|"
    r"[（(，,、；;]\s*英文\s*(?:[）)，,；;。]|$)", re.I)
_ZH_REQ = re.compile(
    r"\b(?:in|into|to)\s+Chinese\b|\bChinese[\s\-]+(?:language|version|text|manuscript|paragraph|review|summary|section)|"
    r"(?:" + _VERB + r")\s*中文" + _NOT_REQ + r"|"
    r"(?<!引用)(?<!参考)(?<!阅读)中文(?:撰写|写作|成稿|版本|段落|稿件?|引言|正文|论文|综述|全文|报告|小节|章节|学术|润色|“|“|「|‘)|"
    r"[（(，,、；;]\s*中文\s*(?:[）)，,；;。]|$)|汉字", re.I)
_BOILER = re.compile(r"仅依据|不能联网|不得虚构|输出可编辑|本案例用于|材料未报告|人工确认项|依据论文材料完成|保持参考文献编号|"
                     r"只能来自材料|固定输入|评分依据")


def target_lang(text):
    t = text or ""
    en, zh = _EN_REQ.search(t), _ZH_REQ.search(t)
    if en and not zh:
        return "en"
    if zh and not en:
        return "zh"
    if en and zh:
        return "en" if en.start() < zh.start() else "zh"
    parts = [p for p in re.split(r"(?<=[。！？!?；;])\s*|(?<=[.])\s+", t) if p.strip() and not _BOILER.search(p)]
    core = " ".join(parts) if parts else t
    cjk = len(re.findall(r"[一-鿿]", core))
    lat = len(re.findall(r"[A-Za-z]+", core))
    return "zh" if cjk > 0.5 * max(1, lat) else "en"


_MAP = [("case_id", r"^(?:case[_\-]?id|caseid|id)$"),
        ("status", r"status|state|状态"),
        ("uncertainty", r"uncertain|open[_\s-]?(?:question|issue|item)|confirm|question|gap|limit|不确定|人工|确认|问题|缺口"),
        ("change_log", r"change|log|edit|diff|revision|note|history|修改|记录|说明|版本"),
        ("evidence_map", r"evidence|source|map|citation|cite|reference|trace|证据|来源|映射|引用|溯源"),
        ("preserved_facts", r"fact|preserv|number|事实|保留|数字"),
        ("deliverable", r"deliver|text|manuscript|draft|product|output|result|final|paper|section|answer|文稿|稿|产物|正文|成稿|结果")]


def standard_key(name):
    """Which standard result block a contract field asks for (case_id, status, uncertainty, change_log, evidence_map,
    preserved_facts, deliverable), or None."""
    n = str(name).lower()
    for std, pat in _MAP:
        if re.search(pat, n):
            return std
    return None


def fill_contract(res, fields, case_id, extra_blocks=None):
    """Give every contract field a value: its own key if already set, else the standard block its name asks for."""
    blocks = dict(res)
    blocks.update(extra_blocks or {})
    blocks["case_id"] = case_id
    for name in fields:
        if name in res and res[name] is not None:
            continue
        std = standard_key(name)
        if std and blocks.get(std) is not None:
            res[name] = blocks[std]
    return res
