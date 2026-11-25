"""Wording patterns and the verbatim-quote verifier used by finish.py (draft-first research-proposal skill)."""
import re

from common import norm, norm_tight

DONE_PATTERNS = [r"我们(已|前期)", r"本课题组已", r"课题组(前期)?已", r"申请人(已|前期)", r"本团队已", r"笔者已", r"本人已",
                 r"(我们|本课题|课题组|申请人|本团队|笔者|本人)[^。；;]{0,12}已(经)?(取得|获得|证明|建立|完成|发现|测得)",
                 r"前期(工作|研究|实验)(已|表明|证明)", r"(本课题组|课题组|我们|本团队)(复算|计算|测算|统计|整理|重新分析)(了|原文|文献|表)",
                 r"\bwe have (shown|demonstrated|established|completed|obtained|found)", r"\bour (previous|prior|preliminary) (work|results|study|data)"]
NEGATION = re.compile(r"(不是|并非|非申请人|未提供|尚未|没有|无|不拟|不将|不把|不作为|不得|不应|not |no |never )", re.I)
HYPE_PATTERNS = [r"首次", r"国际领先", r"国际先进", r"填补.{0,6}空白", r"世界领先", r"突破性", r"\bfirst[- ]ever\b", r"\bworld[- ]leading\b",
                 r"\bunprecedented\b", r"\bfor the first time\b", r"\bgroundbreaking\b"]


def verify_quote(quote, unit_text):
    if not quote or not unit_text:
        return False
    q, t = norm(quote), norm(unit_text)
    parts = [p.strip() for p in re.split(r"\.\.\.|…", q) if p.strip()]
    if not parts:
        return False
    tq = norm_tight(unit_text)
    pos = 0
    for p in parts:
        i = t.find(p, pos)
        if i >= 0:
            pos = i + len(p)
            continue
        if re.sub(r"\s+", "", p) in tq:
            continue
        return False
    return True
