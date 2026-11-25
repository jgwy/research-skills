#!/usr/bin/env python3
"""plcore: shared logic of the academic-polishing skill (stdlib only).

- load_case(): case.json + material (material.json paragraphs, .md/.txt/.tex/.docx drafts), glossary, style guide
- split_sentences(): English / Chinese sentence segmentation that protects abbreviations, decimals, citations, math
- carriers(): the meaning carriers of a sentence that polishing must not change (numbers+units, citation markers,
  figure/table/equation pointers, math, negation, claim strength, causal/association wording, quantifiers, stat terms)
- gate(): compare original vs revised carriers -> hard violations and soft warnings
- lint(): candidate hard errors (grammar heuristics, colloquial/promotional wording, punctuation, spacing, Chinglish)
- glossary + term-drift detection
"""
import csv
import io
import json
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEX = json.loads((HERE.parent / "resources" / "lexicon.json").read_text(encoding="utf-8"))

CJK = re.compile(r"[\u4e00-\u9fff]")


def is_zh(text):
    t = text or ""
    n = len(CJK.findall(t))
    return n > 0 and n >= 0.15 * max(1, len(re.sub(r"\s", "", t)))


def norm(s):
    s = unicodedata.normalize("NFKC", s or "")
    return s.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-").replace("\u2010", "-").replace("\u2011", "-")


# ------------------------------------------------------------------ case loading
def _read_text(p):
    p = Path(p)
    if p.suffix.lower() == ".docx":
        try:
            import zipfile
            with zipfile.ZipFile(p) as z:
                xml = z.read("word/document.xml").decode("utf-8", "ignore")
            paras = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
            out = []
            for para in paras:
                t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", para, flags=re.S))
                out.append(re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", re.sub(r"&amp;", "&", t))))
            return "\n\n".join(x for x in out if x.strip())
        except Exception as e:  # noqa: BLE001
            return ""
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _walk_paragraphs(obj, out, prefix=""):
    """Find paragraph-like dicts in any material JSON shape."""
    if isinstance(obj, dict):
        pid = obj.get("paragraph_id") or obj.get("id") or obj.get("pid")
        txt = obj.get("text") if isinstance(obj.get("text"), str) else None
        if pid and txt is not None:
            out.append({"pid": str(pid), "section": obj.get("section", ""), "kind": obj.get("kind", ""),
                        "text": txt})
            return
        for k, v in obj.items():
            if k in ("references",):
                continue
            _walk_paragraphs(v, out, prefix)
    elif isinstance(obj, list):
        for v in obj:
            _walk_paragraphs(v, out, prefix)


def pc_is_cjk_sentence(t):
    return bool(CJK.search(t)) and len(t) > 30


def split_blocks(text, prefix="P"):
    """Split a plain/Markdown/LaTeX draft into paragraph blocks with ids P001..."""
    text = text.replace("\r\n", "\n")
    blocks, buf = [], []
    for line in text.split("\n"):
        if not line.strip():
            if buf:
                blocks.append("\n".join(buf)); buf = []
        else:
            buf.append(line)
    if buf:
        blocks.append("\n".join(buf))
    HEAD = r"^(#{1,6}\s|\\(sub)*section\*?\{|\\(chapter|paragraph|title|begin|end|item|caption|label)\b)"
    parts = []
    for b in blocks:  # split leading heading/command lines off a block so the prose stays editable
        lines = b.split("\n")
        while len(lines) > 1 and re.match(HEAD, lines[0].strip()):
            parts.append(lines.pop(0))
        parts.append("\n".join(lines))
    out = []
    for i, b in enumerate(parts, 1):
        one = b.strip()
        kind = "heading" if (re.match(HEAD, one) or ("\n" not in one and len(one) < 80 and not re.search(r"[.!?。！？:：;；)\]]$", one)
                                                     and not pc_is_cjk_sentence(one))) else "paragraph"
        out.append({"pid": f"{prefix}{i:03d}", "section": "", "kind": kind, "text": b})
    return out


GLOSS_NAMES = re.compile(r"(gloss|term|术语|词表|vocab)", re.I)
STYLE_NAMES = re.compile(r"(style|guide|风格|规范|要求|instruction)", re.I)
TEXT_EXT = {".md", ".txt", ".tex", ".docx", ".markdown", ".rst"}


def load_case(input_dir="/input"):
    inp = Path(input_dir)
    case = json.loads(_read_text(inp / "case.json"))
    paragraphs, sources, glossary_files, style_files, other = [], [], [], [], []
    files = sorted(p for p in inp.rglob("*") if p.is_file() and p.name not in ("case.json", "task.md"))
    for f in files:
        rel = str(f.relative_to(inp))
        suf = f.suffix.lower()
        if GLOSS_NAMES.search(f.name) and suf in (".csv", ".json", ".md", ".txt", ".xlsx", ".tsv"):
            glossary_files.append(f); continue
        if STYLE_NAMES.search(f.name) and suf in (".md", ".txt", ".json") and "material" not in f.name:
            style_files.append(f); continue
        if suf == ".json" and "reference-anchors" not in f.name:
            try:
                obj = json.loads(_read_text(f))
            except Exception:  # noqa: BLE001
                other.append(rel); continue
            got = []
            _walk_paragraphs(obj, got)
            if got:
                for g in got:
                    g["file"] = rel
                paragraphs.extend(got); sources.append(rel)
            else:
                other.append(rel)
        elif suf in TEXT_EXT:
            stem = re.sub(r"[^A-Za-z0-9]", "", f.stem)[:6].upper() or "D"
            got = split_blocks(_read_text(f), prefix=f"{stem}-P")
            for g in got:
                g["file"] = rel
            paragraphs.extend(got); sources.append(rel)
        else:
            other.append(rel)
    # inline draft text inside case.json
    for key in ("draft", "draft_text", "text", "source_text", "manuscript", "input_text"):
        v = case.get(key)
        if isinstance(v, str) and len(v) > 40:
            got = split_blocks(v, prefix="CASE-P")
            for g in got:
                g["file"] = f"case.json:{key}"
            paragraphs.extend(got); sources.append(f"case.json:{key}")
    return {"case": case, "paragraphs": paragraphs, "sources": sources, "glossary_files": [str(x) for x in glossary_files],
            "style_files": [str(x) for x in style_files], "other_files": other}


def scope_ids(instruction, paragraphs):
    """Paragraph ids named in the instruction (single ids and ranges 'X-P002 至 X-P006'); [] if none."""
    ids = [p["pid"] for p in paragraphs]
    pos = {pid: i for i, pid in enumerate(ids)}
    txt = norm(instruction or "")
    chosen = set()
    rng = re.finditer(r"([A-Za-z0-9]+-P\d{2,4})\s*(?:至|到|~|-|to|through|–)\s*([A-Za-z0-9]+-P\d{2,4})", txt)
    for m in rng:
        a, b = m.group(1), m.group(2)
        if a in pos and b in pos:
            for i in range(min(pos[a], pos[b]), max(pos[a], pos[b]) + 1):
                chosen.add(ids[i])
    for m in re.finditer(r"[A-Za-z0-9]+-P\d{2,4}", txt):
        if m.group(0) in pos:
            chosen.add(m.group(0))
    return [pid for pid in ids if pid in chosen]


# ------------------------------------------------------------------ sentence segmentation
ABBR = ["e.g.", "i.e.", "et al.", "etc.", "Fig.", "Figs.", "Eq.", "Eqs.", "vs.", "cf.", "approx.", "No.", "Nos.", "Dr.",
        "Prof.", "Ref.", "Refs.", "Tab.", "Sect.", "Sec.", "Ch.", "Vol.", "pp.", "St.", "Mr.", "Ms.", "Inc.", "Co.",
        "Ltd.", "resp.", "ca.", "min.", "max.", "Jan.", "Feb.", "Mar.", "Apr.", "Aug.", "Sep.", "Sept.", "Oct.", "Nov.", "Dec."]
_PH = "\u0007"


def _protect(text):
    keep = []

    def sub(m):
        keep.append(m.group(0))
        return f"{_PH}{len(keep)-1}{_PH}"
    t = re.sub(r"\$\$.*?\$\$|\$[^$\n]+\$|\\\(.*?\\\)|\\\[.*?\\\]|\\begin\{(\w+\*?)\}.*?\\end\{\1\}", sub, text, flags=re.S)
    for a in sorted(ABBR, key=len, reverse=True):
        t = re.sub(r"(?<![A-Za-z])" + re.escape(a), lambda m: sub(m), t)
    t = re.sub(r"(?<![\w/])[A-Z]\.(?=\s?[A-Z]\.)|(?<![\w/])[A-Z]\.(?=\s[A-Z][a-z]+,)", sub, t)  # initials
    return t, keep


def _restore(t, keep):
    return re.sub(_PH + r"(\d+)" + _PH, lambda m: keep[int(m.group(1))], t)


def split_sentences(text):
    text = text.strip()
    if not text:
        return []
    if is_zh(text):
        parts = re.split(r"(?<=[。！？!?])(?![”’）)\]])|(?<=[。！？][”’）)])", text)
        out = []
        for p in parts:
            if p.strip():
                out.append(p.strip())
        return out
    t, keep = _protect(text)
    # split after . ! ? (optionally followed by a citation like [12] or closing quote) before an upper-case start
    parts = re.split(r"(?<=[.!?])(?:\s*(?=\[[\d,\s\-–]+\]))?\s+(?=[\"“(\[]?[A-Z0-9\u4e00-\u9fff])|\n+(?=\S)", t)
    out = [_restore(p, keep).strip() for p in parts if p and p.strip()]
    # glue tiny fragments (e.g. a lone "[n].") to the previous sentence
    merged = []
    for s in out:
        if merged and (len(s) < 4 or re.fullmatch(r"[\[\(]?[\d,\s\-–]+[\]\)]?\.?", s)):
            merged[-1] = merged[-1] + " " + s
        else:
            merged.append(s)
    return merged


# ------------------------------------------------------------------ meaning carriers
NUM_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
             "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "twenty": "20", "thirty": "30",
             "hundred": "100", "once": "1", "twice": "2", "single": "1", "double": "2", "half": "0.5", "dozen": "12"}
UNIT_RE = r"(?:%|‰|°C|°|℃|K\b|[µμnmckM]?[gmLlsVAWJ]\b|mm|cm|km|nm|μm|um|kg|mg|μg|ng|mL|ml|μL|L\b|h\b|hr|hrs|min|s\b|ms|Hz|kHz|MHz|GHz|Pa|kPa|MPa|GPa|bar|mol|mmol|μmol|M\b|mM|μM|nM|rpm|dB|eV|keV|MeV|kV|mA|ppm|ppb|wt%|vol%|小时|分钟|秒|天|周|个月|月|年|次|例|名|人|组|倍|克|千克|毫克|毫升|升|米|厘米|毫米|摄氏度|度)"
NUM_RE = re.compile(r"(?<![A-Za-z_\d.])([-+±]?\d+(?:[.,]\d+)*(?:\.\d+)?)(?:\s?(" + UNIT_RE + r"))?")


def numbers(text):
    t = norm(text)
    # drop ids and citation brackets so they are counted by their own gates
    t = re.sub(r"\[[\d,\s\-]+\]", " ", t)
    t = re.sub(r"\b[A-Z][A-Za-z]*\d*-P\d+\b", " ", t)
    out = []
    for m in NUM_RE.finditer(t):
        v = m.group(1).replace(",", "") if re.fullmatch(r"[-+±]?\d{1,3}(,\d{3})+(\.\d+)?", m.group(1)) else m.group(1)
        unit = (m.group(2) or "").replace("℃", "°C").replace("ml", "mL").replace("um", "μm").replace("µ", "μ")
        out.append(v + (unit if unit in ("%", "‰", "°C") else ""))
    for w in re.findall(r"\b(" + "|".join(NUM_WORDS) + r")\b", t, flags=re.I):
        out.append(NUM_WORDS[w.lower()])
    return Counter(out)


def citations(text):
    t = norm(text)
    out = Counter()
    for m in re.finditer(r"\[(\d+(?:\s*[-,]\s*\d+)*)\]", t):
        for part in m.group(1).split(","):
            part = part.strip()
            if "-" in part:
                a, b = [x.strip() for x in part.split("-", 1)]
                if a.isdigit() and b.isdigit() and int(b) - int(a) < 200:
                    for k in range(int(a), int(b) + 1):
                        out[f"[{k}]"] += 1
                    continue
            out[f"[{part}]"] += 1
    for m in re.finditer(r"\\(?:cite|citep|citet|ref|eqref|label|autoref|cref)\{([^}]*)\}", t):
        for k in m.group(1).split(","):
            out["\\" + k.strip()] += 1
    for m in re.finditer(r"\b([A-Z][A-Za-z'\-]+)(?:\s+et\s+al\.?|\s+and\s+[A-Z][A-Za-z'\-]+)?,?\s*\(?((?:19|20)\d\d[a-z]?)\)?", t):
        out[f"{m.group(1)} {m.group(2)}"] += 1
    return out


def pointers(text):
    t = norm(text)
    out = Counter()
    for m in re.finditer(r"\b(Figs?\.?|Figures?|Tables?|Tab\.|Eqs?\.?|Equations?|Supplementary\s+(?:Fig\.?|Figure|Table)|S\d+\s+(?:Fig|Table)|Section|Sect\.)\s*\(?((?:S?\d+[A-Za-z]?)(?:\s*(?:[-,]|and|&)\s*S?\d+[A-Za-z]?)*)", t):
        kind = m.group(1).lower()
        k = "F" if kind.startswith("fig") else "T" if kind.startswith("tab") else "E" if kind.startswith("eq") else "S"
        if kind.startswith("supp"):
            k = "SUP" + k
        for n in re.split(r"\s*(?:,|and|&)\s*", m.group(2)):
            out[f"{k}{n.strip()}"] += 1
    for m in re.finditer(r"(图|表|式|公式|附图|附表)\s*(S?\d+[A-Za-z]?)", t):
        k = {"图": "F", "附图": "SUPF", "表": "T", "附表": "SUPT", "式": "E", "公式": "E"}[m.group(1)]
        out[f"{k}{m.group(2)}"] += 1
    return out


def maths(text):
    return Counter(re.sub(r"\s+", "", m.group(0)) for m in
                   re.finditer(r"\$\$.*?\$\$|\$[^$\n]+\$|\\\(.*?\\\)|\\\[.*?\\\]|\\begin\{(\w+\*?)\}.*?\\end\{\1\}", text, flags=re.S))


def _count(text, words, zh=False):
    t = norm(text).lower()
    c = Counter()
    for w in words:
        wl = w.lower()
        if zh or CJK.search(wl):
            n = t.count(wl)
        elif wl == "n't":
            n = t.count("n't")
        elif wl in ("about", "around"):
            n = len(re.findall(r"(?<![a-z\-])" + wl + r"\s+[~≈]?\d", t))  # approximation sense only
        else:
            n = len(re.findall(r"(?<![a-z\-])" + re.escape(wl) + r"(?![a-z\-])", t))
        if n:
            c[w] += n
    return c


def _neg_zh(text):
    # count Chinese negation morphemes but not inside common non-negating compounds
    t = re.sub(r"(不同|不仅|不断|无论|非常|未来|无机|非线性|不确定度|并不|未能)", lambda m: "X" if m.group(0) not in ("并不", "未能") else "不", text)
    return sum(t.count(w) for w in ("不", "未", "无", "没有", "非", "否", "缺乏"))


QCLASS_EN = {"ALL": ["all", "every", "each", "whole", "entire", "always", "invariably"],
             "MOST": ["most", "majority", "mostly", "generally", "usually", "largely", "predominantly"],
             "MANY": ["many", "much", "numerous", "a lot of", "lots of", "a large number of", "a great number of", "plenty of",
                      "a great deal of", "a large amount of", "large amounts of", "often", "frequently", "multiple", "various"],
             "SOME": ["some", "several", "a few", "a number of", "certain", "sometimes", "occasionally"],
             "FEW": ["few", "minority", "rarely", "seldom", "little"],
             "ONLY": ["only", "solely", "exclusively", "merely"], "BOTH": ["both"], "NONE": ["none", "no one", "nothing"]}
QCLASS_ZH = {"ALL": ["所有", "全部", "全体", "均", "都", "每", "一切", "始终"], "MOST": ["大多数", "多数", "大部分", "通常", "往往"],
             "MANY": ["许多", "大量", "众多", "很多", "诸多"], "SOME": ["部分", "一些", "若干", "某些", "有时"],
             "FEW": ["少数", "极少", "偶尔", "很少"], "ONLY": ["仅", "只", "唯一", "仅仅"]}


def _quant_classes(text, zh):
    table = QCLASS_ZH if zh else QCLASS_EN
    c = Counter()
    t = norm(text).lower()
    for cls, words in table.items():
        n = 0
        for w in sorted(words, key=len, reverse=True):
            if zh:
                k = t.count(w); t = t.replace(w, " ")
            else:
                pat = r"(?<![a-z\-])" + re.escape(w) + r"(?![a-z\-])"
                k = len(re.findall(pat, t)); t = re.sub(pat, " ", t)
            n += k
        if n:
            c[cls] = n
    return c


def carriers(text):
    zh = is_zh(text)
    lang_hedge = LEX["hedge_zh"] if zh else LEX["hedge_en"]
    lang_boost = LEX["booster_zh"] if zh else LEX["booster_en"]
    return {
        "numbers": numbers(text), "citations": citations(text), "pointers": pointers(text), "math": maths(text),
        "latex": Counter(re.findall(r"\\[A-Za-z]+\*?", re.sub(r"\$[^$]*\$", " ", text))),
        "negation": _neg_zh(text) if zh else sum(_count(text, LEX["negation_en"]).values()),
        "hedge": _count(text, lang_hedge, zh), "booster": _count(text, lang_boost, zh),
        "causal": sum(_count(text, LEX["causal_zh"] if zh else LEX["causal_en"], zh).values()),
        "assoc": sum(_count(text, LEX["assoc_zh"] if zh else LEX["assoc_en"], zh).values()),
        "quant": _quant_classes(text, zh),
        "stat": _count(text, LEX["stat_zh"] if zh else LEX["stat_en"], zh),
    }


def _diff(a, b):
    lost = a - b
    added = b - a
    return dict(lost), dict(added)


def _strength_delta(a, b):
    """Readable hedge/booster difference, e.g. "booster 'completely' removed; hedge 'may' added"."""
    out = []
    for kind in ("hedge", "booster"):
        for w in sorted(set(a[kind]) | set(b[kind])):
            n0, n1 = a[kind].get(w, 0), b[kind].get(w, 0)
            if n1 < n0:
                out.append(f"{kind} '{w}' removed")
            elif n1 > n0:
                out.append(f"{kind} '{w}' added")
    return "; ".join(out) or "hedge/booster balance changed"


def gate(orig, new, cross_lang=False):
    """Return (hard, soft): lists of human-readable findings. Hard = facts/pointers changed; soft = strength drift."""
    a, b = carriers(orig), carriers(new)
    hard, soft = [], []
    for key, label in (("numbers", "NUMBER"), ("citations", "CITATION"), ("pointers", "FIG/TABLE/EQ POINTER"), ("math", "MATH"), ("latex", "LATEX COMMAND")):
        lost, added = _diff(a[key], b[key])
        if lost or added:
            hard.append(f"{label} changed: lost {sorted(lost)} added {sorted(added)}")
    if not cross_lang:
        if b["negation"] < a["negation"]:
            hard.append(f"NEGATION lost ({a['negation']} -> {b['negation']})")
        elif b["negation"] > a["negation"]:
            soft.append(f"NEGATION added ({a['negation']} -> {b['negation']})")
        h0, h1 = sum(a["hedge"].values()), sum(b["hedge"].values())
        s0, s1 = sum(a["booster"].values()), sum(b["booster"].values())
        if h1 < h0 or s1 > s0:
            soft.append("STRENGTHENED: " + _strength_delta(a, b))
        if h1 > h0 or s1 < s0:
            soft.append("WEAKENED: " + _strength_delta(a, b))
        if b["causal"] > a["causal"] and b["assoc"] <= a["assoc"] or (b["assoc"] < a["assoc"] and b["causal"] >= a["causal"] and a["assoc"]):
            if b["causal"] != a["causal"] or b["assoc"] != a["assoc"]:
                soft.append(f"CAUSALITY shift: causal {a['causal']}->{b['causal']}, association {a['assoc']}->{b['assoc']}")
        # quantifier CLASSES must survive; a reduplicated quantifier (许许多多 -> 众多) is not a lost quantifier
        lq, aq = _diff(Counter(set(+a["quant"])), Counter(set(+b["quant"])))
        if lq or aq:
            soft.append(f"QUANTIFIER changed: lost {sorted(lq)} added {sorted(aq)}")
        ls, as_ = _diff(a["stat"], b["stat"])
        if ls or as_:
            soft.append(f"STAT TERM changed: lost {sorted(ls)} added {sorted(as_)}")
    return hard, soft


# ------------------------------------------------------------------ lint (candidate errors, shown to the model)
SV_PLURAL = r"(participants|patients|subjects|samples|specimens|results|data|studies|values|groups|cells|mice|rats|authors|we|they|these|those|both groups|measurements|findings|methods|models)"
SV_SING = r"(this study|the study|this paper|the method|the model|the sample|each|every|it|this|the result|the value|the group|the patient|the participant)"


def lint(text):
    t = text
    out = []
    if is_zh(t):
        for w in LEX["colloquial_zh"]:
            if w in t:
                out.append(f"colloquial '{w}'")
        for w in LEX["promo_zh"]:
            if w in t:
                out.append(f"promotional/unsupported '{w}' (check the claim; flag, do not invent support)")
        if re.search(r"[\u4e00-\u9fff][,;:?!](?!\d)", t) or re.search(r"[,;:](?=[\u4e00-\u9fff])", t):
            out.append("half-width punctuation inside Chinese text (use ，；：)")
        if re.search(r"的的|了了|是是", t):
            out.append("repeated character")
        if re.search(r"使用的是.{0,20}进行的|进行了?.{0,6}的研究", t):
            out.append("redundant 是…的 / 进行 construction")
        if re.search(r"\d\s+(?:小时|分钟|天|周|个月|例|名)", t):
            out.append("space between number and Chinese unit")
        return out
    low = t.lower()
    for w in LEX["colloquial_en"]:
        if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
            out.append(f"colloquial '{w}'")
    for w in LEX["contraction_en"]:
        if w in low:
            out.append(f"contraction '{w}'")
    for w in LEX["chinglish_en"]:
        if w in low:
            out.append(f"non-idiomatic '{w}'")
    for w in LEX["promo_en"]:
        if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
            out.append(f"promotional '{w}' (do not change claim strength silently; flag)")
    for m in re.finditer(r"\b(\w+)\s+\1\b", t, flags=re.I):
        if m.group(1).lower() not in ("that", "had", "is"):
            out.append(f"repeated word '{m.group(0)}'")
    for m in re.finditer(r"\b(a)\s+([aeiou]\w+)", t, flags=re.I):
        if not re.match(r"(uni|use|usu|uti|eu|one|once|ur[aeiouy])", m.group(2), re.I):
            out.append(f"article: '{m.group(0)}' -> an?")
    for m in re.finditer(r"\b(an)\s+([b-df-hj-np-tv-z]\w+)", t, flags=re.I):
        if not re.match(r"(hour|honest|honou?r|heir|x-|mri|nmr|sem|fda|lcd|mr\b|s\b)", m.group(2), re.I):
            out.append(f"article: '{m.group(0)}' -> a?")
    for m in re.finditer(r"\b" + SV_PLURAL + r"\s+(was|has|is|does)\b", t, flags=re.I):
        out.append(f"subject-verb agreement? '{m.group(0)}'")
    for m in re.finditer(r"\b" + SV_SING + r"\s+(were|have|are|do)\b", t, flags=re.I):
        out.append(f"subject-verb agreement? '{m.group(0)}'")
    for m in re.finditer(r"\b(\d+(?:\.\d+)?)(mm|cm|km|nm|mg|kg|mL|ml|min|Hz|kHz|MPa|kPa|Pa|kV|mA|K)\b", t):
        out.append(f"no space between number and unit '{m.group(0)}'")
    for m in re.finditer(r"\d\s+%", t):
        out.append(f"space before % '{m.group(0)}'")
    if re.search(r"\s[,.;:](?!\d)", t):
        out.append("space before punctuation")
    if re.search(r"[，。；：（）、]", t):
        out.append("full-width Chinese punctuation in English text")
    if re.search(r"[a-z][.;:,](?=[A-Za-z]{2})", t) and not re.search(r"(e\.g|i\.e|et al|vs)\.", t):
        out.append("missing space after punctuation")
    if t.count("(") != t.count(")") or t.count("[") != t.count("]"):
        out.append("unbalanced brackets")
    if len(t) > 380:
        out.append(f"long sentence ({len(t)} chars): consider splitting if it does not change meaning")
    if re.match(r"^(and|but|so|also|besides)\b", t, flags=re.I):
        out.append("sentence starts with a conjunction")
    # structural candidates (v3.1): what a single editing pass most often leaves behind
    if re.match(r"^(?:In order to|To|Using|By using|Based on|Considering|Taking)\s[^,]{3,220},\s+(?!we\b|our\b|the authors\b)[^,;]{0,120}?"
                r"\b(?:was|were|is|are|has been|have been)\s+\w+(?:ed|en|wn|lt|ht)\b", t):
        out.append("dangling purpose/participle clause? its implied agent is not the subject (e.g. 'To study X, we used Y')")
    for m in re.finditer(r"\b(?:a (?:large|great|small) amount of|amount of|less)\s+(?:the\s+)?([a-z]+s)\b", t, flags=re.I):
        if not re.search(r"(ss|us|is|gas|ics|ness)$", m.group(1), re.I):
            out.append(f"quantity word with a count noun? '{m.group(0)}' (amounts of / many / fewer)")
    for m in re.finditer(r"\bfor ([A-Za-z0-9]+) than (?!for\b|that\b|in\b|at\b|with\b|by\b|\d)([A-Za-z0-9]+)", t):
        out.append(f"incomplete comparison? '{m.group(0)}' (than for ...)")
    if re.match(r"^(?:Put|Place|Set|Take|Add|Use|Dry|Weigh|Cut|Mix|Heat|Keep|Seal|Measure)\s", t):
        out.append("imperative (lab-notebook) sentence: rewrite as a past-tense report")
    return out


# ------------------------------------------------------------------ glossary and term drift
def load_glossary(paths):
    """Rows: {term, preferred, forbidden[], other, file}. Accepts CSV/TSV/JSON/Markdown tables."""
    rows = []
    for p in paths:
        p = Path(p)
        raw = _read_text(p)
        table = []
        if p.suffix.lower() == ".json":
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    obj = obj.get("terms") or obj.get("glossary") or [{"term": k, "preferred": v} for k, v in obj.items()]
                table = [list(o.values()) for o in obj if isinstance(o, dict)]
                header = list(obj[0].keys()) if obj and isinstance(obj[0], dict) else []
                table = [header] + table
            except Exception:  # noqa: BLE001
                table = []
        elif p.suffix.lower() in (".md", ".txt") and "|" in raw:
            for line in raw.splitlines():
                if line.strip().startswith("|") and not re.match(r"^\|[\s\-:|]+\|$", line.strip()):
                    table.append([c.strip() for c in line.strip().strip("|").split("|")])
        else:
            dialect = "excel-tab" if "\t" in raw.splitlines()[0] else "excel"
            table = list(csv.reader(io.StringIO(raw), dialect=dialect))
        if not table:
            continue
        header = [h.strip().lower() for h in table[0]]

        def col(*names):
            for i, h in enumerate(header):
                if any(n in h for n in names):
                    return i
            return None
        ci_term = 0
        ci_pref = col("preferred", "standard", "target", "use", "推荐", "标准", "统一", "规范", "译")
        ci_forb = col("forbid", "avoid", "variant", "禁用", "不用", "避免", "错误")
        ci_en = col("english", "英文", "en")
        for r in table[1:]:
            if not r or not any(c.strip() for c in r):
                continue
            g = lambda i: (r[i].strip() if i is not None and i < len(r) else "")  # noqa: E731
            pref = g(ci_pref) or g(ci_term)
            forb = [x.strip() for x in re.split(r"[;；|、]|,\s|，", g(ci_forb)) if x.strip()]
            rows.append({"term": g(ci_term), "preferred": pref, "forbidden": forb,
                         "other": {header[i] if i < len(header) else str(i): r[i] for i in range(len(r)) if i not in (ci_term, ci_pref, ci_forb)},
                         "file": p.name})
    return rows


def glossary_conflicts(rows):
    out = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            same = a["term"].lower() == b["term"].lower()
            cross = a["preferred"].lower() in [x.lower() for x in b["forbidden"]] or b["preferred"].lower() in [x.lower() for x in a["forbidden"]]
            if (same and a["preferred"].lower() != b["preferred"].lower()) or cross:
                out.append(f"'{a['term']}': preferred '{a['preferred']}' ({a['file']}) vs '{b['preferred']}' ({b['file']})")
    for a in rows:  # a row whose own note says it conflicts or needs the author's confirmation is never applied silently
        note = " ".join(str(v) for v in (a.get("other") or {}).values())
        if re.search(r"conflict|confirm|unsure|uncertain|冲突|矛盾|确认|待定|存疑", note, re.I):
            out.append(f"'{a['term']}': its own glossary note asks for confirmation ({note.strip()[:80]})")
    return out


_PAREN_TAIL = re.compile(r"\s*[(（][^()（）]{1,40}[)）]\s*$")


def bare_form(preferred):
    """'glacier mass index (GMI)' -> ('glacier mass index', 'GMI'); '冰川' -> ('冰川', '')."""
    m = _PAREN_TAIL.search(preferred)
    if not m:
        return preferred.strip(), ""
    return preferred[:m.start()].strip(), m.group(0).strip().strip("()（）").strip()


def forbidden_hits(text, form, gloss):
    """Occurrences of a forbidden variant that are not part of any glossary preferred form (川 inside 冰川)."""
    if not term_hits(text, form):
        return 0
    protect = [bare_form(x["preferred"])[0] for x in gloss if x.get("preferred")] + [x["preferred"] for x in gloss if x.get("preferred")]
    _, done, skipped = safe_sweep(text, form + "\u0000", [form], protect)
    return len(done) + len(skipped)


def safe_sweep(text, preferred, forbidden, protect=()):
    """Replace forbidden variants with the preferred form only where this is mechanically safe.
    Never touches a match that overlaps an existing preferred/protected form (川 inside 冰川), that is glued to
    a hyphen, a negating prefix (non-, un-, 非) or that would duplicate the neighbouring word (mountain + mountain
    glacier). Abbreviation-like variants (GM index) become the abbreviation; others the bare term without its
    parenthetical definition (first-use definitions are the editor's job). Returns (new_text, replaced, skipped)."""
    bare, abbr = bare_form(preferred)
    spans = []
    for form in {preferred, bare, *protect}:
        if not form:
            continue
        if CJK.search(form):
            i = text.find(form)
            while i >= 0:
                spans.append((i, i + len(form))); i = text.find(form, i + 1)
        else:
            for m in re.finditer(r"(?<![A-Za-z])" + re.escape(form) + r"(?![A-Za-z])", text, flags=re.I):
                spans.append(m.span())
    replaced, skipped = [], []
    for f in sorted([x for x in forbidden if x], key=len, reverse=True):
        cjk = bool(CJK.search(f))
        pat = re.escape(f) if cjk else r"(?<![A-Za-z\-])" + re.escape(f) + r"(?![A-Za-z\-])"
        flags = 0 if cjk or re.search(r"[A-Z]", f) else re.I
        for m in re.finditer(pat, text, flags=flags):
            a, b = m.span()
            if any(not (b <= x or a >= y) for x, y in spans):
                continue
            before, after = text[max(0, a - 12):a], text[b:b + 3]
            rep = abbr if (abbr and re.search(r"[A-Z]{2,}", f)) else bare
            if re.search(r"(?:\bnon|\bun|非)[\s\-]?$", before, re.I) or after.startswith("-"):
                skipped.append(f); continue
            first = rep.split()[0].lower() if rep.split() else ""
            k = before.lower().rstrip()
            if first and not cjk and k.endswith(first) and not f.lower().startswith(first) and \
                    (len(k) == len(first) or not k[-len(first) - 1].isalpha()):
                a = a - len(before) + (len(k) - len(first))  # absorb the duplicated neighbouring word
            if not cjk and text[m.start()].isupper() and rep[:1].islower() and \
                    (m.start() == 0 or re.search(r"[.!?]\s*$", text[:m.start()])):
                rep = rep[0].upper() + rep[1:]  # keep sentence-initial capitalisation
            spans.append((a, b))
            replaced.append((a, b, rep, f))
    if not replaced:
        return text, [], skipped
    replaced.sort()
    new, last = [], 0
    for a, b, rep, f in replaced:
        if a < last:
            continue
        new.append(text[last:a]); new.append(rep); last = b
    new.append(text[last:])
    return "".join(new), [f"'{f}'→'{rep}'" for _, _, rep, f in replaced], skipped


def term_hits(text, form):
    if not form:
        return 0
    if CJK.search(form):
        return text.count(form)
    return len(re.findall(r"(?<![A-Za-z\-])" + re.escape(form) + r"(?![A-Za-z])", text, flags=re.I if not re.search(r"[A-Z].*[a-z]|/", form) else 0))


def drift_clusters(text):
    """Auto-detected spelling variants of one concept: hyphen/space/closed compounds, abbreviation case, US/UK."""
    if is_zh(text):
        return []
    t = norm(text)
    words = re.findall(r"[A-Za-z][A-Za-z]+(?:[- ][A-Za-z]+)?", t)
    groups = {}

    def k_(w):
        k = re.sub(r"[- ]", "", w.lower())
        return k[:-1] if k.endswith("s") and len(k) > 4 else k
    for w in set(re.findall(r"\b[A-Za-z]+-[A-Za-z]+\b", t)):
        groups.setdefault(k_(w), set()).add(w)
    for w in set(re.findall(r"(?=\b([A-Za-z]{3,} [A-Za-z]{3,})\b)", t)):
        if k_(w) in groups:
            groups[k_(w)].add(w)
    for w in set(re.findall(r"\b[A-Za-z]{6,}\b", t)):
        if k_(w) in groups:
            groups[k_(w)].add(w)
    out = []
    for key, forms in groups.items():
        low = {f.lower() for f in forms}
        if len(low) > 1:
            out.append(sorted(forms))
    # abbreviation case variants (HbA1c vs HBA1c, NaCl vs Nacl)
    ab = {}
    for w in set(re.findall(r"\b[A-Za-z][A-Za-z0-9/]*[A-Z][A-Za-z0-9/]*\b|\b[A-Za-z]{1,3}/[A-Za-z]{1,3}\b", t)):
        ab.setdefault(w.lower(), set()).add(w)
    for k, forms in ab.items():
        if len(forms) > 1:
            out.append(sorted(forms))
    low = t.lower()
    for us, uk in LEX["us_uk_pairs"]:
        if re.search(r"\b" + us, low) and re.search(r"\b" + uk, low):
            out.append([us + "*", uk + "*"])
    _ = words
    return out


def abbreviations(paragraph_texts):
    """Abbreviations defined as 'long form (ABBR)'; report used-before-definition and multiple definitions."""
    full = "\n".join(paragraph_texts)
    defs = {}
    for m in re.finditer(r"([A-Za-z][A-Za-z\- ]{3,60}?)\s*\(([A-Z][A-Za-z0-9/\-]{1,9}s?)[;,)]", full):
        defs.setdefault(m.group(2), []).append(m.start())
    issues = []
    for ab, pos in defs.items():
        first_use = re.search(r"(?<![A-Za-z(])" + re.escape(ab) + r"(?![A-Za-z])", full)
        if first_use and first_use.start() < pos[0] - 2 and full[first_use.start() - 1] != "(":
            issues.append(f"{ab}: used before its definition")
        if len(pos) > 1:
            issues.append(f"{ab}: defined {len(pos)} times")
    for ab in sorted(set(re.findall(r"(?<![.\w/-])(?:[A-Z]{2,6}s?|[A-Z][a-z]?/[A-Z])(?![.\w/-])", full))):
        if ab not in defs and ab.rstrip("s") not in defs and ab not in ("DNA", "RNA", "USA", "UK", "CT", "II", "III", "IV", "SPSS", "PCR", "AND", "OR", "NOT"):
            issues.append(f"{ab}: never defined in the scoped text (define at first use if the target genre requires it)")
    return issues[:25]
