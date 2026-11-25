"""Post-hoc alignment: attach source paragraph ids to an untagged draft, so the audit and the paragraph comparison
work on text the model wrote freely. Numbers are the strong signal; wording is used only above a threshold."""
import re

from .audit import TAG, best_source_sentence
from .facts import FIGREF, FIGREF_ZH, source_number_set
from .textutil import numbers_in, split_heading_blocks, split_sentences

LEX_MIN = float("inf")  # wording-only links can mis-map sentences; link by numbers (or own tags) only


def _sig_numbers(text):
    """Numbers worth aligning on: skip bare small integers (list markers, ordinals) and figure/table labels."""
    t = FIGREF_ZH.sub(" ", FIGREF.sub(" ", text))
    out = set()
    for v, raw, unit in numbers_in(t):
        if not unit and v == int(v) and abs(v) <= 12:
            continue
        out.add(round(v, 6))
    return out


def autotag(md, paras):
    """Return (tagged_markdown, stats). Sentences that already carry [[...]] tags are left as they are."""
    usable = [p for p in paras if (p.get("kind") or "") not in ("reference", "title")]
    nums = source_number_set(usable)
    stats = {"sentences": 0, "by_numbers": 0, "by_wording": 0, "untagged": 0, "pre_tagged": 0}
    out_blocks = []
    md = split_heading_blocks(md)
    for raw0 in re.split(r"(\n\s*\n)", md):
        if not raw0.strip() or raw0.lstrip().startswith("#") or raw0.lstrip().startswith("|"):
            out_blocks.append(raw0)
            continue
        # list items and hard line breaks stay on their own lines
        lines = raw0.split("\n") if re.search(r"(?m)^\s*(?:[-*+]|\d+[.)、])\s*", raw0) and "\n" in raw0 else [raw0]
        out_lines = []
        for raw in lines:
            if not raw.strip():
                out_lines.append(raw)
                continue
            out_lines.append(_tag_text(raw, nums, usable, stats))
        out_blocks.append("\n".join(out_lines))
    return "".join(out_blocks), stats


def _tag_text(raw, nums, usable, stats):
    if True:
        new = []
        for s in split_sentences(raw):
            stats["sentences"] += 1
            if TAG.search(s):
                stats["pre_tagged"] += 1
                new.append(s)
                continue
            ids = _by_numbers(s, nums, usable)
            if ids:
                stats["by_numbers"] += 1
            else:
                best, score = best_source_sentence(s, usable, [])
                if best and score >= LEX_MIN:
                    ids = [best[0]]
                    stats["by_wording"] += 1
            if ids:
                new.append(f"{s} [[{','.join(ids)}]]")
            else:
                stats["untagged"] += 1
                new.append(s)
        joiner = "" if re.search(r"[一-鿿]", raw) else " "
        lead = re.match(r"^\s*(?:[-*+]|\d+[.)、])\s*", raw)
        text = joiner.join(new)
        if lead and not text.startswith(lead.group(0)):
            body = text.lstrip()
            if body.startswith(lead.group(0).strip()):
                body = body[len(lead.group(0).strip()):].lstrip()
            text = lead.group(0) + body
        return text


def _by_numbers(sentence, nums, paras):
    """Smallest set of paragraphs (max 3) that covers the sentence's significant numbers; ties broken by wording."""
    dn = _sig_numbers(sentence)
    if not dn:
        return []
    cover = {}
    for v in dn:
        for pid in nums.get(v, ()):
            cover.setdefault(pid, set()).add(v)
    if not cover:
        return []
    by_id = {p["id"]: p for p in paras}
    lex = {}

    def lex_score(pid):
        if pid not in lex:
            p = by_id.get(pid)
            lex[pid] = best_source_sentence(sentence, [p], [])[1] if p else 0
        return lex[pid]

    chosen, left = [], set(dn)
    while left and len(chosen) < 4:
        pid = max(cover, key=lambda i: (len(cover[i] & left), lex_score(i)))
        gain = cover[pid] & left
        if not gain:
            break
        chosen.append(pid)
        left -= gain
    order = [p["id"] for p in paras]
    return sorted(chosen, key=order.index)
