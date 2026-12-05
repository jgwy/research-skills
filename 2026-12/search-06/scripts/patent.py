#!/usr/bin/env python3
"""Patent and technical-literature search over a finite supplied corpus (stdlib only).

  patent.py build                   parse every patent document / export row: numbers by type AND by role on the
                                    page (own number, own application, prior publication, related application,
                                    priority, cited reference), INID / label fields, claims, cross-source field
                                    conflicts, observed family groups with their basis, claim-1 comparisons of the
                                    members of one application/family, legal-status evidence by source
  patent.py records [--from 0 --n 3]  one block per patent record
  patent.py number 'US 6,900,017'   normalise a number, say its type and every place (and role) it occurs
  patent.py claims --rec P1 [--n 3] claims of one record (numbered, independent marked)
  patent.py diff --a P1 --b P2 [--claim 1]   word-level difference between two claim versions
  patent.py topic --query '(sensor OR probe) AND membrane*'  boolean topic search over patents AND papers
                                    (logged to /app/work/topic_log.json so the query is reproducible)
  patent.py check                   merge /app/work/answers/*.json, validate (numbers exist in the material,
                                    quotes verbatim), write all deliverables and /app/output/result.json
"""
import argparse
import csv
import difflib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srclib as S  # noqa: E402

KIT = "patentkit 2.0.0"
PDB = os.path.join(S.WORK, "patents.json")
ANS = os.path.join(S.WORK, "answers.json")
TLOG = os.path.join(S.WORK, "topic_log.json")
INID = {"10": "document_number", "11": "document_number", "12": "document_kind_label", "19": "office", "21": "application_number",
        "22": "filing_date", "23": "other_dates", "30": "foreign_priority", "43": "publication_date", "45": "grant_date",
        "51": "int_cl", "52": "us_cl", "54": "title", "56": "references_cited", "57": "abstract", "58": "field_of_search",
        "60": "provisional_data", "62": "division_data", "63": "continuation_data", "65": "prior_publication_data",
        "71": "applicant", "72": "inventors", "73": "assignee", "74": "attorney", "75": "inventors", "76": "inventors",
        "81": "designated_states", "84": "designated_states", "86": "pct_filing", "87": "pct_publication"}
OCR_FIX = str.maketrans({"l": "1", "I": "1", "O": "0", "o": "0", "S": "5", "B": "8"})
ROLE_RANK = {"own_number": 0, "own_application": 1, "own_prior_publication": 2, "priority": 3, "related_application": 4,
             "pct": 5, "mention": 7, "cited_reference": 8, "classification": 9}
OWN_ROLES = ("own_number", "own_application", "own_prior_publication", "priority", "related_application", "pct")


def ocr_digits(tok):
    """fix letter/digit OCR confusions inside a token that is mostly digits."""
    if sum(c.isdigit() for c in tok) >= max(4, int(len(tok) * 0.6)):
        return tok.translate(OCR_FIX), tok.translate(OCR_FIX) != tok
    return tok, False


KIND = r"(?:\s?(A[1-9lI]|B[1-9lI]|E|S|P[1-9]?|C[1-9]?|U))?"
NUM_PATTERNS = [
    ("us_publication", re.compile(r"\bUS\s*(?:Pub(?:lication)?\.?\s*(?:No\.?)?\s*:?\s*)?(20\d\d)\s*/?\s*(0\d{6})\s*(A[129lI])?(?![\d])", re.I)),
    ("us_barcode", re.compile(r"\bUS0(\d{7,8})(B[12]|E|S|A)\b")),
    ("us_grant", re.compile(r"\b(?:US|U\.S\.)\s*(?:Pat(?:ent)?\.?\s*(?:No\.?)?\s*)?((?:RE|D|PP)?\s?\d{1,2},?\d{3},?\d{3})\s*(B[12lI]|E|S|A)?(?![\d,])", re.I)),
    ("us_grant", re.compile(r"(?:Patent\s+No\.?|Pat\.\s*No\.?)\s*:?\s*((?:RE|D)?\s?\d{1,2},\d{3},\d{3})\s*(B[12lI]|E|S)?\b", re.I)),
    ("us_application", re.compile(r"(?:\bUS\s*|(?<![\d/A-Za-z]))(0[89]|1[0-9]|2[0-9])/(\d{3}),?(\d{3})(?![\d])")),
    ("us_provisional", re.compile(r"(?:\bUS\s*|(?<![\d/A-Za-z]))(6[0-3])/(\d{3}),?(\d{3})(?![\d])")),
    ("pct_application", re.compile(r"\bPCT/([A-Z]{2})(\d{2,4})/(\d{5,6})\b")),
    ("wo_publication", re.compile(r"\bW[O0]\s*((?:19|20)?\d{2})\s*/?\s*(\d{5,6})\s*(A[1-9lI])?\b", re.I)),
    ("ep", re.compile(r"\bEP\s*(\d(?:\s?\d){6})\s*(A[1-9]|B[1-9])?\b", re.I)),
    ("cn", re.compile(r"\bCN\s*(\d{9}|\d{12}\.?\d?)\s*([A-Z]\d?)?\b", re.I)),
    ("jp", re.compile(r"\bJP\s*((?:19|20)\d\d-?\d{5,6}|\d{7})\s*([A-Z]\d?)?\b", re.I)),
    ("other", re.compile(r"\b(DE|GB|FR|KR|CA|AU)\s*(\d{6,10})\s*([A-Z]\d?)?\b")),
]


def _kind(k):
    return (k or "").upper().replace("L", "1").replace("I", "1")


def normalise(kind, m):
    g = [x for x in m.groups()]
    if kind == "us_publication":
        return f"US{g[0]}{g[1]}{_kind(g[2])}", "publication (pre-grant)"
    if kind == "us_barcode":
        return f"US{int(g[0])}{g[1]}", "grant (patent number)" if g[1] != "A" else "publication"
    if kind == "us_grant":
        num = re.sub(r"[,\s]", "", g[0]).upper()
        k = _kind(g[1])
        return f"US{num}{k}", "grant (patent number)" if k.startswith(("B", "E", "S")) or not k else "publication"
    if kind == "us_application":
        return f"US{g[0]}/{g[1]}{g[2]}", "application number"
    if kind == "us_provisional":
        return f"US{g[0]}/{g[1]}{g[2]}", "provisional application number (priority)"
    if kind == "pct_application":
        yr = g[1] if len(g[1]) == 4 else ("20" + g[1] if int(g[1]) < 50 else "19" + g[1])
        return f"PCT/{g[0]}{yr}/{g[2].zfill(6)}", "PCT application number"
    if kind == "wo_publication":
        yr = g[0] if len(g[0]) == 4 else ("20" + g[0] if int(g[0]) < 50 else "19" + g[0])
        return f"WO{yr}{g[1].zfill(6)}{_kind(g[2])}", "WO publication"
    if kind == "ep":
        k = (g[1] or "").upper()
        epn = re.sub(r"\s", "", g[0])
        return f"EP{epn}{k}", "EP grant" if k.startswith("B") else "EP publication"
    if kind == "cn":
        return f"CN{g[0]}{(g[1] or '').upper()}", "CN number"
    if kind == "jp":
        return f"JP{g[0]}{(g[1] or '').upper()}", "JP number"
    return f"{g[0]}{g[1]}{(g[2] or '')}", "other office number"


def base_num(n):
    """number without kind code (US20100123456A1 -> US20100123456; EP1234567B1 -> EP1234567)."""
    return re.sub(r"(A\d|B\d|C\d|U|E|S|P\d?)$", "", n or "")


# ---------------------------------------------------------------- roles on the page
ROLE_MARKERS = [
    ("own_number", r"\((?:10|11)\)|Patent\s+No\.?\s*:|Pub\.\s*No\.?\s*:|International\s+Publication\s+Number|Publication\s+number\s*:"),
    ("own_application", r"\(21\)|Appl\.\s*No\.?\s*:?|Application\s+(?:number|No\.?)\s*:|International\s+Application\s+Number"),
    ("filed", r"\(22\)|\bFiled\s*:|Date\s+of\s+filing|International\s+Filing\s+Date"),
    ("own_prior_publication", r"\(65\)|Prior\s+Publication\s+Data"),
    ("related_application", r"\((?:60|62|63|64)\)|Related\s+U\.?\s?S\.?\s+Application\s+Data|Provisional\s+application\s+No|"
                            r"continuation(?:-in-part)?\s+of\s+(?:application|Ser)|division(?:al)?\s+of\s+(?:application|Ser)|"
                            r"CROSS[- ]REFERENCE\s+TO\s+RELATED|claims?\s+(?:the\s+)?(?:benefit|priority)\s+(?:of|to|from)\s+(?:U\.?S\.?|application|provisional|Ser)"),
    ("priority", r"\(30\)|Foreign\s+Application\s+Priority\s+Data|Priority\s+Data"),
    ("pct", r"\((?:86|87)\)|PCT\s+(?:Filed|No|Pub)"),
    ("cited_reference", r"\(56\)|References\s+Cited|PATENT\s+DOCUMENTS|OTHER\s+PUBLICATIONS|Cited\s+by|Patent\s+Citations|"
                        r"Documents\s+cited|citations\s+in\s+the\s+search\s+report|Search\s+Report"),
    ("classification", r"\((?:51|52|58)\)|Int\.\s*C[l1I]|U\.\s?S\.\s*C[l1I]|Field\s+of\s+Classification|\bCPC\b|\bIPC\b"),
    ("text", r"\(57\)|\bABSTRACT\b|\(54\)|\(7[1-6]\)|\(4[35]\)|BACKGROUND|SUMMARY|DETAILED\s+DESCRIPTION|BRIEF\s+DESCRIPTION|"
             r"(?:What|That)\s+is\s+claimed|We\s+claim|I\s+claim|\(84\)|\(81\)|Designated"),
]
ROLE_RX = re.compile("|".join(f"(?P<r{i}>{rx})" for i, (_, rx) in enumerate(ROLE_MARKERS)), re.I)


def role_map(text):
    """-> sorted list of (pos, role) markers."""
    out = []
    for m in ROLE_RX.finditer(text):
        for i, (role, _) in enumerate(ROLE_MARKERS):
            if m.group(f"r{i}"):
                out.append((m.start(), role))
                break
    return out


def role_at(markers, pos, front_end):
    role = None
    for p, r in markers:
        if p > pos:
            break
        role = r
    if role in (None, "filed", "text"):
        role = "mention"
    if pos > front_end and role in ("own_number", "own_application", "pct", "classification", "cited_reference", "own_prior_publication"):
        role = "mention"   # later pages: only explicit related-application / priority statements keep a role
    return role


def find_numbers(text, front_end=None):
    """every patent-like number with its normalised form, type, OCR flag and role on the page."""
    out = []
    fixed_text = re.sub(r"\b[\dlIOo,/]{6,14}\b", lambda m: ocr_digits(m.group(0))[0], text)
    markers = role_map(text)
    fe = len(text) if front_end is None else front_end
    for src, t in (("text", text), ("ocr_fixed", fixed_text)):
        for kind, rx in NUM_PATTERNS:
            for m in rx.finditer(t):
                norm, typ = normalise(kind, m)
                ctx = S.norm_ws(t[max(0, m.start() - 70): m.end() + 30])
                out.append({"normalised": norm, "type": typ, "raw": m.group(0).strip(), "pos": m.start(), "context": ctx,
                            "ocr_corrected": src == "ocr_fixed" and m.group(0) not in text,
                            "role": role_at(markers, m.start(), fe)})
    # foreign priority numbers written as '(SE) ..... 0000 111' or '0000111 2 May 2001 (02.05.2001) SE'
    for p, r in markers:
        if r != "priority" or p > fe:
            continue
        zone = text[p:p + 400]
        nxt = re.search(r"\n\s*\((?!30)\d\d\)|Publication\s+Classification|\(51\)", zone[4:])
        zone = zone[: (nxt.start() + 4) if nxt else 400]
        for m in re.finditer(r"\(([A-Z]{2})\)[ .…]*([\d][\d ,.]{5,16}\d)", zone):
            digits = re.sub(r"[ ,]", "", m.group(2)).split(".")[0]
            out.append({"normalised": f"{m.group(1)}{digits}", "type": f"{m.group(1)} application number (foreign priority)", "raw": m.group(0).strip(),
                        "pos": p + m.start(), "context": S.norm_ws(zone[:160]), "ocr_corrected": False, "role": "priority"})
        for m in re.finditer(r"\b(\d[\d.,/ ]{5,14}\d)\s+\d{1,2}\s+\w+\s+(?:19|20)\d\d\s*(?:\([\d.]+\))?\s*([A-Z]{2})\b", zone):
            digits = re.sub(r"[ ,]", "", m.group(1))
            out.append({"normalised": f"{m.group(2)}{digits}", "type": f"{m.group(2)} application number (foreign priority)", "raw": m.group(0).strip(),
                        "pos": p + m.start(), "context": S.norm_ws(zone[:160]), "ocr_corrected": False, "role": "priority"})
    # EP-style own application number 'Application number: 01234567.8'
    for m in re.finditer(r"Application\s+number\s*:?\s*(\d{8})\.?\d?", text[:fe], re.I):
        if re.search(r"EUROPEAN|EP\s?\d", text[:fe]):
            out.append({"normalised": f"EP{m.group(1)}", "type": "EP application number", "raw": m.group(0).strip(), "pos": m.start(),
                        "context": S.norm_ws(text[max(0, m.start() - 40): m.end() + 30]), "ocr_corrected": False, "role": "own_application"})
    res, keys = [], set()
    for x in sorted(out, key=lambda x: (x["pos"], x["ocr_corrected"])):
        k = (x["normalised"], x["pos"] // 6)
        if k in keys or any(y["normalised"] == x["normalised"] and abs(y["pos"] - x["pos"]) < 6 for y in res[-6:]):
            continue
        keys.add(k)
        res.append(x)
    # a short grant-like match that is only a cited-reference serial ("4,702,318 A") must not become an own number
    return res


# ---------------------------------------------------------------- fields
LABEL_FIELDS = [
    ("application_number", r"Appl\.\s*No\.?\s*:?\s*([^\n]{4,30})"),
    ("filing_date", r"(?:\(22\)\s*)?(?:Filed|Date\s+of\s+filing|International\s+Filing\s+Date)\s*:?\s*([^\n]{6,40})"),
    ("publication_date", r"(?:Pub\.\s*Date|Date\s+of\s+publication|International\s+Publication\s+Date)\s*:?\s*([^\n]{6,40})"),
    ("grant_date", r"Date\s+of\s+Patent\s*:?\s*([^\n]{6,30})"),
    ("assignee", r"Assignee\s*:?\s*([^\n]{3,120})"),
    ("applicant", r"Applicants?\s*(?:\([^)]*\))?\s*:?\s*([^\n]{3,120})"),
    ("inventors", r"Inventors?\s*:?\s*([^\n]{3,160})"),
]


def inid_fields(text):
    """(54) Title ... (73) Assignee ... -> dict; label-based fallbacks for OCR pages where codes and values split."""
    f = {}
    parts = re.split(r"\((\d{2})\)\s*", text)
    for i in range(1, len(parts) - 1, 2):
        code, val = parts[i], S.norm_ws(parts[i + 1])[:600]
        if code in INID and len(val) > 2 and not re.fullmatch(r"[\W\d]*", val[:6]):
            f.setdefault(INID[code], val)
    for k, rx in LABEL_FIELDS:
        m = re.search(rx, text, re.I)
        if m and (k not in f or len(f[k]) < 4):
            f[k] = S.norm_ws(m.group(1))[:200]
    for k in ("assignee", "applicant"):
        if f.get(k):
            f[k] = re.split(r"\(\*\)|\bNotice\b|\(\d{2}\)|Subject to any disclaimer", f[k])[0].strip(" ;,")
            f[k] = re.sub(r"^(?:Assignee|Applicants?)\s*(?:\([^)]*\))?\s*:\s*", "", f[k], flags=re.I)
    for k in ("filing_date", "publication_date", "grant_date"):
        if k in f:
            m = DATE_RX.search(f[k])
            if m:
                f[k] = m.group(1)
            else:
                f.pop(k)   # label read but no date next to it (OCR layout): leave the field empty
    if f.get("title"):   # drop classification debris that OCR column mixing glued to the title
        f["title"] = re.split(r"\s\(\d{4}\.\d\d\)|\s[A-H]\d\d[A-Z]\s?\d|\s(?:Applicant|Inventors?)\s*:", f["title"])[0].strip()
    if not f.get("title") or re.fullmatch(r"[\W\dA-Z]{0,4}[\d\s/A-Z]*\d[\dA-Z\s]*", f.get("title", "")):
        # OCR: title is an upper-case block of words (not a number line) near the top
        for m in re.finditer(r"(?m)^((?:[A-Z][A-Z,;/\- ]{2,}[A-Z]\s*\n){1,4})", text[:5000]):
            cand = S.norm_ws(m.group(1))
            if len(re.findall(r"[A-Z]{3,}", cand)) >= 2 and not re.search(r"UNITED STATES|PATENT APPLICATION|INTERNATIONAL|EUROPEAN|WORLD", cand):
                f["title"] = cand
                break
    return f


DATE_RX = re.compile(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},\s*(?:19|20)\d\d|(?:19|20)\d\d-\d\d-\d\d|\d{1,2}\.\d{1,2}\.(?:19|20)\d\d|\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+(?:19|20)\d\d)\b")
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def iso_date(s):
    """'Mar. 9,2021' / '09.03.2021' / '2021-03-09' / '9 March 2021' -> '2021-03-09' (None if not a date)."""
    if not s:
        return None
    s = str(s)
    m = re.search(r"((?:19|20)\d\d)-(\d\d)-(\d\d)", s)
    if m:
        return m.group(0)
    m = re.search(r"\b([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2}),\s*((?:19|20)\d\d)", s)
    if m and m.group(1).lower()[:3] in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(1).lower()[:3]]:02d}-{int(m.group(2)):02d}"
    m = re.search(r"\b(\d{1,2})\s+([A-Z][a-z]+)\s+((?:19|20)\d\d)", s)
    if m and m.group(2).lower()[:3] in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(2).lower()[:3]]:02d}-{int(m.group(1)):02d}"
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.((?:19|20)\d\d)", s)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return None


CLAIM_START = re.compile(r"(what\s+is\s+claimed\s+is|that\s+which\s+is\s+claimed|the\s+invention\s+claimed\s+is|we\s+claim|i\s+claim|"
                         r"claims?\s*:|\n\s*claims\s*\n|patentansprüche|revendications)", re.I)


def claims_of(text):
    m = None
    for mm in CLAIM_START.finditer(text):
        after = text[mm.end(): mm.end() + 400]
        if re.search(r"(?:^|\n|\s)1\s*[.)]\s*(?:An?|The|In|Method|Apparatus|[A-Z])", after):
            m = mm
            break
    start = m.end() if m else None
    if start is None:   # no header: last '1. A ...' followed by '2. The ... claim 1'
        for mm in re.finditer(r"(?m)^\s*1\s*[.)]\s+(?:An?|The|In)\b", text):
            if re.search(r"(?m)^\s*2\s*[.)]\s+.{0,80}claim\s+1\b", text[mm.start(): mm.start() + 6000], re.S):
                start = mm.start()
        if start is None:
            return []
    body = text[start:]
    end = re.search(r"\n\s*(\* \* \* \* \*|\*\s*\*\s*\*|abstract of the disclosure|references cited|EUROPEAN SEARCH REPORT)\b", body, re.I)
    if end and end.start() > 200:
        body = body[:end.start()]
    body = re.sub(r"\n=== page \d+ ===\n", "\n", body)
    body = re.sub(r"\n(?:US|EP|WO)\s?[\d,/ ]{6,16}\s?[AB]\d?\s*\n", "\n", body)   # running page headers
    body = re.sub(r"\s(?:US|EP)\s?\d{1,2},\d{3},\d{3}(?:\s?B\d)?(?:\s\d{1,2})?(?=\s|$)", " ", body)   # inline header + page number
    items = re.split(r"(?:(?<=\n)|(?<=[.;:]\s)|^)\s*(\d{1,3})\s*[.)]\s+(?=[A-Z(])", body)
    cl = []
    for i in range(1, len(items) - 1, 2):
        n, t = int(items[i]), S.norm_ws(items[i + 1])
        if cl and n != cl[-1]["n"] + 1:
            if n == cl[-1]["n"] + 2:   # one claim number lost by OCR: keep numbering honest
                cl.append({"n": cl[-1]["n"] + 1, "text": "[claim text not separable in the OCR text]", "independent": None, "depends_on": None})
            else:
                cl[-1]["text"] = (cl[-1]["text"] + f" {n}. " + t)[:3000]
                continue
        if not cl and n != 1:
            continue
        dep = re.search(r"\b(?:of|in|to|according\s+to|as\s+claimed\s+in|as\s+defined\s+in|as\s+recited\s+in|as\s+set\s+forth\s+in)\s+(?:any\s+(?:one\s+)?of\s+)?claims?\s+(\d+)", t[:300], re.I)
        cl.append({"n": n, "text": t[:3000], "independent": not dep, "depends_on": int(dep.group(1)) if dep else None})
    return cl


def classif(text):
    ipc = sorted(set(re.findall(r"\b([A-H]\d{2}[A-Z])\s?(\d{1,4}/\d{2,6})\b", re.sub(r"\b([A-H])O(?=\d[A-Z])", r"\g<1>0", text))))
    return [f"{a} {b}" for a, b in ipc][:30]


# ---------------------------------------------------------------- segmentation of documents holding several front pages
FRONT_RX = re.compile(r"\(12\)\s*(?:United\s+States\s+Patent|Patent\s+Application\s+Publication|INTERNATIONAL\s+APPLICATION|EUROPEAN)|"
                      r"\(19\)\s*(?:United\s+States|World\s+Intellectual|Europ)|INTERNATIONAL\s+APPLICATION\s+PUBLISHED\s+UNDER", re.I)


LINE_HDR = re.compile(r"(?m)^\s*[(\[]?\s*(?:12|19)\s*\)")


def segments(t):
    """front-page header clusters mark document starts; a second cluster far from the first is a new document.
    Header codes (12)/(19) at a line start count only near the top of a page (or anywhere in a text file without
    page marks, e.g. an OCR dump of several front pages)."""
    pages = [m.end() for m in re.finditer(r"=== page \d+ ===", t)]
    cands = [m.start() for m in FRONT_RX.finditer(t)]
    for m in LINE_HDR.finditer(t):
        if not pages or any(0 <= m.start() - p < 1500 for p in pages):
            cands.append(m.start())
    starts = []
    for c in sorted(cands):
        if not starts or c - starts[-1] > 1500:
            starts.append(c)
    if len(starts) <= 1:
        return [(0, len(t))]
    starts[0] = 0
    return [(starts[k], starts[k + 1] if k + 1 < len(starts) else len(t)) for k in range(len(starts))]


def _patent_from_text(e, t, seg, offset, nseg):
    pg2 = t.find("=== page 2 ===")
    front_end = pg2 if pg2 > 0 else min(len(t), 9000)
    nums = find_numbers(t, front_end)
    fields = inid_fields(t[:front_end])
    is_patent = bool(re.search(r"united states patent|patent application publication|\(\d{2}\)\s|what is claimed|we claim|"
                               r"international (publication|application)|patent cooperation treaty|kind code|european patent", t[:20000], re.I)) and bool(nums)
    return is_patent, {
        "rec": None, "doc": e["doc_id"], "source_file": e["file"],
        "locator": (f"segment {seg + 1}/{nseg} starting at char {offset} of {e['doc_id']} (merged-document boundary kept)" if seg is not None else f"whole document {e['doc_id']}"),
        "source_kind": "office facsimile / document text" + (" (OCR pages %s)" % e.get("ocr_pages") if e.get("ocr_pages") else ""),
        "grade": "green" if e["file"].lower().endswith(".pdf") else "yellow",
        "fields": fields, "numbers": nums[:120], "claims": claims_of(t), "classification": classif(t[:front_end]),
        "dates": sorted({d for d in DATE_RX.findall(t[:front_end])})[:20], "title": fields.get("title", "")[:250],
        "merged_segment": seg is not None, "problems": list(e.get("problems", [])), "chars": len(t),
        "ocr_pending": e.get("ocr_pending", [])}


EXPORT_KEYS = {"publication_number", "patent_number", "pub_number", "publicationnumber", "publication number", "doc_number", "document_number",
               "pn", "patent", "number", "kind_code"}
APP_KEYS = ("application_number", "applicationnumber", "appl_no", "application", "app_number", "application no")
PRI_KEYS = ("priority_number", "priority_numbers", "priority", "priorities", "priority_claims")
STATUS_KEYS = ("legal_status", "status", "ifi_status", "legalstatus", "current_status")
FAMILY_KEYS = ("family_id", "family", "simple_family_id", "inpadoc_family_id", "family_members", "also_published_as")


def _patent_from_row(d, source_file, locator):
    low = {str(k).lower(): k for k in d}
    num_key = next((low[k] for k in low if k in EXPORT_KEYS or k.replace("_", " ") in EXPORT_KEYS), None)
    if not num_key:
        return None
    nums = []

    def add(val, role, field):
        for x in (val if isinstance(val, list) else [val]):
            if x is None:
                continue
            xs = str(x)
            hs = find_numbers(xs) or find_numbers("US " + xs) or ([] if not re.fullmatch(r"[A-Z]{2}[\d.]+[A-Z]?\d?", xs.strip()) else
                                                                  [{"normalised": re.sub(r"\.\d[A-Z]?\d?$", "", xs.strip()), "type": "application number", "raw": xs, "pos": 0, "context": xs, "ocr_corrected": False}])
            for h in hs[:3]:
                h = dict(h)
                h["role"] = role
                h["context"] = f"{field}: {xs}"[:160]
                nums.append(h)

    add(d[num_key], "own_number", num_key)
    for k in low:
        if k in APP_KEYS:
            add(d[low[k]], "own_application", low[k])
        elif k in PRI_KEYS:
            add(d[low[k]], "priority", low[k])
    for k in low:
        if k in ("events", "family_members", "also_published_as", "related", "citations", "cited_by"):
            v = d[low[k]]
            for ev in (v if isinstance(v, list) else [v]):
                evs = json.dumps(ev, ensure_ascii=False) if not isinstance(ev, str) else ev
                role = "related_application" if re.search(r"priority to|continuation|division|related", evs, re.I) else (
                    "own_prior_publication" if re.search(r"publication of", evs, re.I) else ("cited_reference" if "cit" in k else "mention"))
                for h in find_numbers(evs)[:4]:
                    h = dict(h)
                    h["role"] = role
                    h["context"] = f"{k}: {evs}"[:200]
                    nums.append(h)
    title = next((d[low[k]] for k in ("title", "invention_title", "name") if k in low), "")
    cl = next((d[low[k]] for k in ("claims", "claim", "claim_1", "claim1") if k in low), None)
    claims = []
    if isinstance(cl, list):
        for i, c in enumerate(cl):
            ct = c if isinstance(c, str) else (c.get("text") or c.get("claim_text") or json.dumps(c, ensure_ascii=False))
            dep = re.search(r"\b(?:of|according to|as claimed in)\s+claims?\s+(\d+)", ct, re.I)
            claims.append({"n": i + 1, "text": S.norm_ws(ct)[:3000], "independent": not dep, "depends_on": int(dep.group(1)) if dep else None})
    elif isinstance(cl, str) and cl.strip():
        claims = claims_of("What is claimed is:\n" + cl) or [{"n": 1, "text": S.norm_ws(cl)[:3000], "independent": True, "depends_on": None, "note": "claim text as exported"}]
    fields = {k: (v if isinstance(v, (str, int, float)) or v is None else json.dumps(v, ensure_ascii=False)[:500]) for k, v in d.items() if str(k).lower() not in ("claims",)}
    return {"rec": None, "doc": None, "source_file": source_file, "locator": locator,
            "source_kind": "export row (secondary unless the file says official)", "grade": "yellow",
            "fields": fields, "numbers": nums, "claims": claims, "classification": classif(json.dumps(d, ensure_ascii=False)),
            "dates": sorted(set(DATE_RX.findall(json.dumps(d, ensure_ascii=False))))[:20], "title": title if isinstance(title, str) else json.dumps(title)[:200],
            "merged_segment": False, "problems": [], "chars": len(json.dumps(d))}


def _norm_field(k, v):
    if v is None:
        return None
    s = S.norm_ws(str(v))
    if k.endswith("date"):
        return iso_date(s)
    if k == "application_number":
        h = find_numbers(s) or find_numbers("US " + s)
        return h[0]["normalised"] if h else re.sub(r"\.\d[A-Z]?\d?$", "", s.upper().replace(" ", ""))
    if k == "assignee":
        s = re.sub(r"^(?:assignee|applicants?)\s*(?:\([^)]*\))?\s*:\s*", "", s, flags=re.I)
        s = re.split(r"[,;(]|\s\d{4,5}\s", s)[0]
        s = re.sub(r"\b(company|co|corp|corporation|inc|ltd|limited|gmbh|ag|llc|plc|sa|kk)\b\.?", " ", s.lower())
        return re.sub(r"[^a-z0-9]+", " ", s).strip()[:60]
    if k == "title":
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()[:80]
    return s


def _export_field(p, names):
    low = {str(k).lower(): v for k, v in p["fields"].items()}
    for n in names:
        if n in low and low[n] not in (None, ""):
            return low[n]
    if names is STATUS_KEYS or names is FAMILY_KEYS:      # column names vary by export: legal_status_aggregator, inpadoc_family ...
        stem = "status" if names is STATUS_KEYS else "famil"
        for k, v in low.items():
            if stem in k and "date" not in k and v not in (None, ""):
                return v
    return None


def _classes(p):
    """main-group level class codes (e.g. A01B1) of a record: office document classification or an export cpc/ipc column."""
    raw = list(p.get("classification") or [])
    if not p["doc"]:
        for k, v in p["fields"].items():
            if re.search(r"cpc|ipc|class", str(k), re.I) and v:
                raw += re.split(r"[;,|]", str(v))
    out = set()
    for c in raw:
        m = re.match(r"\s*([A-H]\d{2}[A-Z])\s*(\d{1,4})\s*/", str(c))
        if m:
            out.add(m.group(1) + m.group(2))
    return out


def compare_sources(a, b):
    """field-level comparison of the same publication seen in two sources -> list of {field, a, b, agree}."""
    pairs = [("application_number", ["application_number"]), ("filing_date", ["filing_date"]), ("publication_date", ["publication_date", "grant_date"]),
             ("title", ["title"]), ("assignee", ["assignee", "assignee_original", "applicant"])]
    out = []
    ca, cb = _classes(a), _classes(b)                      # classification: a conflict only when neither set contains the other
    if ca and cb:
        agree = ca <= cb or cb <= ca
        out.append({"field": "classification", "a": ", ".join(sorted(ca))[:120], "b": ", ".join(sorted(cb))[:120], "agree": agree,
                    **({} if agree else {"note": "office documents print IPC/CPC at publication; exports may show later reclassification"})})
    for f, names in pairs:
        va = own_field(a, f, names)
        vb = own_field(b, f, names)
        if va is None or vb is None:
            continue
        na, nb = _norm_field(f, va), _norm_field(f, vb)
        if not na or not nb or (f in ("title", "assignee") and (len(na) < 4 or len(nb) < 4 or re.search(r"classification|application number|publication date", na))):
            continue   # unreadable on one side (OCR layout): not comparable, not a conflict
            agree = bool(na and nb) and (S.title_sim(na, nb) >= 0.8 or na in nb or nb in na)
        else:
            agree = na == nb
        out.append({"field": f, "a": str(va)[:120], "b": str(vb)[:120], "agree": agree})
    return out


def own_field(p, f, names):
    if p["doc"]:
        if f == "application_number":
            n = next((x["normalised"] for x in p["numbers"] if x["role"] == "own_application"), None)
            return n
        if f == "publication_date":
            return p["fields"].get("grant_date") or p["fields"].get("publication_date")
        if f == "assignee":
            return p["fields"].get("assignee") or p["fields"].get("applicant")
        return p["fields"].get(f) or (p["title"] if f == "title" else None)
    return _export_field(p, names)


# ---------------------------------------------------------------- build
def cmd_build():
    srcs = S.load_json(os.path.join(S.WORK, "sources.json"), []) or []
    recs = S.load_json(os.path.join(S.WORK, "records.json"), []) or []
    pats, papers, notes, others = [], [], [], []
    for e in srcs:
        if not e.get("doc_id"):
            continue
        t = S.read_text(os.path.join(S.WORK, "docs", e["doc_id"] + ".txt"))
        t = re.sub(r"^# D\d+ source: .*\n", "", t)
        segs = segments(t)
        for k, (b0, b1) in enumerate(segs):
            ok, p = _patent_from_text(e, t[b0:b1], k if len(segs) > 1 else None, b0, len(segs))
            if ok:
                pats.append(p)
            elif len(segs) == 1:
                looks_paper = bool(re.search(r"\babstract\b|\bdoi\b|10\.\d{4,9}/|journal|proceedings|introduction", t[:6000], re.I)) and \
                    not re.search(r"log|access|licen|permission|readme|notes?\b", e["file"], re.I)
                (papers if looks_paper else others).append({"doc": e["doc_id"], "source_file": e["file"], "title": S.norm_ws(t[:3000]).split("  ")[0][:200],
                                                            "kind": "technical_literature_document" if looks_paper else "other_document (log / notes; not a publication)"})
        if len(segs) > 1:
            notes.append(f"{e['file']}: {len(segs)} front pages in one text (merged OCR / bundled documents); split into segments, fields kept per segment")
    patent_files = set()
    for e in srcs:
        f = e["file"]
        if f in ("case.json",) or not f.lower().endswith((".json", ".csv", ".jsonl")):
            continue
        rows = []
        if f.lower().endswith(".csv"):
            try:
                rd = list(csv.DictReader(open(os.path.join(S.INPUT, f), encoding="utf-8-sig", errors="replace")))
                rows = [(f"row {i + 2}", r) for i, r in enumerate(rd)]
            except Exception:
                rows = []
        else:
            o = S.load_json(os.path.join(S.INPUT, f))

            def walk(x, path):
                if isinstance(x, dict):
                    keys = {str(k).lower() for k in x}
                    if keys & EXPORT_KEYS and keys & {"title", "invention_title", "abstract", "claims", "assignee", "assignee_original", "applicants", "inventors", "application_number"}:
                        rows.append((path, x))
                        return
                    for k, v in x.items():
                        walk(v, f"{path}.{k}")
                elif isinstance(x, list):
                    for i, v in enumerate(x):
                        walk(v, f"{path}[{i}]")
            walk(o, "$")
        for loc, d in rows:
            p = _patent_from_row(d, f, loc)
            if p and p["numbers"]:
                pats.append(p)
                patent_files.add(f)
    for r in recs:
        if r.get("source_file") in patent_files:
            continue
        papers.append({"rec": r["rec_id"], "source_file": r.get("source_file"), "locator": r.get("locator"), "title": r.get("title"), "doi": r.get("doi"),
                       "year": r.get("year"), "venue": r.get("venue"), "authors": (r.get("authors") or [])[:4] if isinstance(r.get("authors"), list) else r.get("authors"),
                       "kind": "technical_literature_record", "abstract": (r.get("abstract") or "")[:600]})
    for i, p in enumerate(pats):
        p["pid"] = f"P{i + 1}"
        own = [n for n in p["numbers"] if n["role"] == "own_number"]
        own.sort(key=lambda n: (0 if n["type"].startswith(("grant", "publication", "WO", "EP", "CN", "JP")) else 1, n["pos"]))
        p["primary_number"] = own[0]["normalised"] if own else next((n["normalised"] for n in p["numbers"] if n["role"] not in ("cited_reference", "classification")), None)
        fname = os.path.basename(p["source_file"]).upper()
        if p["primary_number"] and p["doc"] and base_num(p["primary_number"]) not in re.sub(r"[^A-Z0-9]", "", fname) and re.search(r"(US|EP|WO|CN|JP)\d{6,}", fname):
            p["problems"].append(f"file name {os.path.basename(p['source_file'])} differs from the number printed in the document ({p['primary_number']}); the printed number is used")
        if p["primary_number"]:
            pb = base_num(p["primary_number"])
            p["numbers"] = [n for n in p["numbers"] if n["role"] in ("own_number",) or base_num(n["normalised"]) != pb]
            own_app = {n["normalised"] for n in p["numbers"] if n["role"] == "own_application"}
            for n in p["numbers"]:
                if n["role"] in ("related_application", "priority") and n["normalised"] in own_app and n["role"] != "own_application":
                    n["role"] = "own_application_mention"
        if p["doc"]:
            txt = S.read_text(os.path.join(S.WORK, "docs", p["doc"] + ".txt"))
            if re.search(r"\(30\)\s*Foreign\s+Application\s+Priority", txt[:12000], re.I) and not any(n["role"] == "priority" for n in p["numbers"]):
                p["problems"].append("a priority heading is printed but no number was parsed under it; check the page")
        p["family_id_field"] = next((str(p["fields"].get(k)) for k in p["fields"] if str(k).lower() in FAMILY_KEYS and isinstance(p["fields"].get(k), (str, int))), None)
    links, conflicts = make_links(pats)
    fams = families(pats, links)
    status = status_evidence(pats)
    comps = claim_comparisons(pats, fams)
    S.save_json(PDB, {"kit": KIT, "patents": pats, "papers": papers, "other_documents": others, "links": links, "families": fams, "conflicts": conflicts,
                      "status_evidence": status, "claim_comparisons": comps, "notes": notes})
    print(f"[build] {KIT}: patent records={len(pats)} technical literature={len(papers)} links={len(links)} family groups={len(fams)} conflicts={len(conflicts)}")
    for p in pats:
        roles = {}
        for n in p["numbers"]:
            if n["role"] in OWN_ROLES:
                roles.setdefault(n["role"], []).append(n["normalised"])
        rs = "; ".join(f"{r}={','.join(dict.fromkeys(v))[:70]}" for r, v in roles.items())
        ncited = sum(1 for n in p["numbers"] if n["role"] == "cited_reference")
        print(f"  {p['pid']} [{p['grade']}] {p['primary_number']} {p['source_file'][-38:]} claims={len(p['claims'])} indep={[c['n'] for c in p['claims'] if c['independent']][:5]} | {p['title'][:60]}")
        print(f"      {rs[:260]}" + (f"; cited refs={ncited}" if ncited else ""))
        for pr in p["problems"][:2]:
            print(f"      problem: {pr[:180]}")
        if p.get("ocr_pending"):
            print(f"      OCR NOT FINISHED for pages {p['ocr_pending']}: re-run ingest.py, then build")
    for f in fams:
        print(f"  family {f['group']}: {f['members']} type={f['type']} basis={'; '.join(f['basis'])[:200]}")
    for c in conflicts[:12]:
        print(f"  CONFLICT {c['a']}/{c['b']} {c['field']}: {c['va']} vs {c['vb']}")
    for c in comps[:6]:
        print(f"  claim-1 {c['a_number']} -> {c['b_number']}: sim {c['similarity']} ({c['a_category']} -> {c['b_category']}); {len(c['added_limitation_clauses'])} added clause(s): {[x[:70] for x in c['added_limitation_clauses'][:3]]}")
    for n in notes:
        print("  note:", n[:200])
    print(f"  papers: {len(papers)} (first: {', '.join(str(x.get('title'))[:40] for x in papers[:3])})")
    cmd_check(quiet=True)
    for r in source_register(db(), {}):
        for c in r.get("provenance_conflicts", []):
            print(f"  PROVENANCE {r['source']}: {c[:220]}")
    print("[build] wrote a first /app/output/result.json; next: records / claims / topic, then answers/Q*.json and check")


def make_links(pats):
    links, conflicts = [], []
    for i, a in enumerate(pats):
        a_own = {n["normalised"]: n["role"] for n in a["numbers"] if n["role"] in OWN_ROLES}
        a_app = {n["normalised"] for n in a["numbers"] if n["role"] == "own_application"}
        a_pri = {n["normalised"] for n in a["numbers"] if n["role"] == "priority"}
        a_rel = {n["normalised"] for n in a["numbers"] if n["role"] in ("related_application", "own_prior_publication")}
        a_cit = {base_num(n["normalised"]) for n in a["numbers"] if n["role"] == "cited_reference"}
        for b in pats[i + 1:]:
            b_app = {n["normalised"] for n in b["numbers"] if n["role"] == "own_application"}
            b_pri = {n["normalised"] for n in b["numbers"] if n["role"] == "priority"}
            b_rel = {n["normalised"] for n in b["numbers"] if n["role"] in ("related_application", "own_prior_publication")}
            b_cit = {base_num(n["normalised"]) for n in b["numbers"] if n["role"] == "cited_reference"}
            pa, pb = a["primary_number"], b["primary_number"]
            if pa and pb and pa == pb:
                cmp = compare_sources(a, b)
                links.append({"a": a["pid"], "b": b["pid"], "type": "same_publication", "basis": f"same publication {pa} in two sources ({a['source_file']} / {b['source_file']})",
                              "strength": "same document", "field_check": cmp})
                for c in cmp:
                    if not c["agree"]:
                        conflicts.append({"a": a["pid"], "b": b["pid"], "field": c["field"], "va": c["a"], "vb": c["b"], "number": pa,
                                          "handling": "report both values with their sources; prefer the office document; flag for human review"})
                continue
            if a_app & b_app:
                links.append({"a": a["pid"], "b": b["pid"], "type": "same_application", "basis": f"same application number {sorted(a_app & b_app)} (own application field of both)",
                              "strength": "strong: two publications of one application (e.g. pre-grant publication and grant)"})
                continue
            shared_pri = (a_pri & b_pri) | (a_pri & b_app) | (b_pri & a_app)
            if shared_pri:
                links.append({"a": a["pid"], "b": b["pid"], "type": "shared_priority", "basis": f"priority/application number {sorted(shared_pri)} shared",
                              "strength": "strong: same priority claim (simple-family evidence if all priorities match)"})
                continue
            rel = (a_rel & (b_app | {pb})) | (b_rel & (a_app | {pa}))
            if rel:
                links.append({"a": a["pid"], "b": b["pid"], "type": "related_application", "basis": f"related-application / prior-publication data names {sorted(rel)}",
                              "strength": "observed relation (continuation/division/prior publication): extended family evidence, check priority data"})
                continue
            if (pa and base_num(pa) in b_cit) or (pb and base_num(pb) in a_cit):
                links.append({"a": a["pid"], "b": b["pid"], "type": "citation", "basis": "one document cites the other in its references", "strength": "citation only (not a family relation)"})
                continue
            if a["title"] and b["title"] and S.title_sim(a["title"], b["title"]) > 0.85:
                links.append({"a": a["pid"], "b": b["pid"], "type": "same_title", "basis": f"near-identical titles (sim {S.title_sim(a['title'], b['title'])})",
                              "strength": "weak: same title only (not a family proof)"})
    fam = {}
    for p in pats:
        if p.get("family_id_field"):
            fam.setdefault(p["family_id_field"], []).append(p["pid"])
    for f_id, ps in fam.items():
        for x in ps[1:]:
            links.append({"a": ps[0], "b": x, "type": "export_family_id", "basis": f"same family id '{f_id}' in a secondary export", "strength": "secondary-source family claim (verify against priority data)"})
    return links, conflicts


def families(pats, links):
    parent = {p["pid"]: p["pid"] for p in pats}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    strong = ("same_publication", "same_application", "shared_priority", "related_application", "export_family_id")
    for l in links:
        if l["type"] in strong:
            parent[find(l["a"])] = find(l["b"])
    groups = {}
    for p in pats:
        groups.setdefault(find(p["pid"]), []).append(p["pid"])
    P = {p["pid"]: p for p in pats}
    out = []
    for k, (root, mem) in enumerate(sorted(groups.items(), key=lambda x: int(x[1][0][1:]))):
        ls = [l for l in links if l["a"] in mem and l["b"] in mem and l["type"] in strong]
        pubs = sorted({P[m]["primary_number"] for m in mem if P[m]["primary_number"]})
        types = {l["type"] for l in ls}
        priority_sets = {m: sorted({n["normalised"] for n in P[m]["numbers"] if n["role"] == "priority"})
                         for m in mem}
        observed = {tuple(numbers) for numbers in priority_sets.values() if numbers}
        all_reported = all(priority_sets.values())
        if len(pubs) <= 1:
            ftype = "single publication" + (" (seen in several sources)" if len(mem) > 1 else "")
        elif types <= {"same_publication", "same_application"}:
            ftype = "one application, several publications (simple family core)"
        elif "related_application" in types:
            ftype = "one family by domestic benefit (division/continuation of a member's application): shares that earliest filing; whether it is the same DOCDB simple family depends on the priority set, so report it as extended family with the basis"
        elif "shared_priority" in types:
            if len(observed) == 1 and all_reported:
                ftype = "simple family candidate (identical nonempty observed priority sets)"
            elif len(observed) > 1:
                ftype = "extended family candidate (overlapping or transitively linked nonidentical priority sets)"
            else:
                ftype = "priority-linked family; simple family unresolved because a member lacks its priority set"
        else:
            ftype = "secondary-source family claim only"
        out.append({"group": f"F{k + 1}", "members": mem, "publications": pubs, "type": ftype, "observed_priority_sets": priority_sets,
                    "basis": [f"{l['a']}-{l['b']}: {l['basis']}" for l in ls] or ["no family link observed"],
                    "completeness": "observed links in the supplied material only; not exhaustive"})
    return out


def status_evidence(pats):
    out = []
    for p in pats:
        ev = {"pid": p["pid"], "number": p["primary_number"], "source": p["source_file"], "grade": p["grade"],
              "current_official_status": "unknown (no dated official register extract in the material)"}
        if p["doc"]:
            if p["fields"].get("grant_date"):
                ev["last_observed_event"] = f"granted, Date of Patent {p['fields']['grant_date']} (INID 45, office document)"
            elif p["fields"].get("publication_date"):
                ev["last_observed_event"] = f"published {p['fields']['publication_date']} (INID 43, office document); grant not shown in this document"
            else:
                ev["last_observed_event"] = "not in material (no dated event read from the front page)"
        else:
            st = _export_field(p, STATUS_KEYS)
            evs = _export_field(p, ("events",))
            exp = _export_field(p, ("retrieved", "exported", "export_date", "retrieved_at"))
            ev["secondary_status"] = f"{st} according to {p['source_file']}" + (f", retrieved {exp}" if exp else ", retrieval date not stated") + "; not verified against an official register" if st else "not in this export"
            if evs:
                ev["secondary_events"] = str(evs)[:600]
        out.append(ev)
    return out


def _order(p):
    k = re.search(r"(A\d|B\d|C\d)$", p["primary_number"] or "")
    d = iso_date(p["fields"].get("grant_date") or p["fields"].get("publication_date") or _export_field(p, ("publication_date",))) or "9999"
    return (d, 0 if (k and k.group(1).startswith("A")) else 1)


def _clean_claim(t):
    t = re.sub(r"\s\(\d{1,3}[a-z']?(?:,\s?\d{1,3}[a-z']?)*\)", "", t)          # EP reference numerals "(1)", "(12, 14)"
    t = re.sub(r"(\w)[-\u2010]\s+([a-z])", r"\1\2", t)                        # line-break hyphenation "hous- ing"
    return t


def _wdiff(ta, tb):
    wa, wb = _clean_claim(ta).split(), _clean_claim(tb).split()
    sm = difflib.SequenceMatcher(None, wa, wb)
    added, removed = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op in ("replace", "delete"):
            removed.append(" ".join(wa[i1:i2])[:200])
        if op in ("replace", "insert"):
            added.append(" ".join(wb[j1:j2])[:200])
    return round(sm.ratio(), 2), added, removed, len(wa), len(wb)


def _clauses(t):
    t = _clean_claim(t)
    parts = re.split(r";\s*|:\s+|,?\s+(?=wherein\b)|,?\s+(?=such that\b)|,?\s+(?=whereby\b)", t)
    return [S.norm_ws(p) for p in parts if len(p.split()) >= 4]


def clause_diff(ta, tb):
    """clauses (split at ';', ':', 'wherein', 'such that') of b with no close counterpart in a = added limitations;
    clauses of a with no counterpart in b = dropped. Tolerant to OCR noise (ratio >= 0.75 counts as same)."""
    ca, cb = _clauses(ta), _clauses(tb)

    def best(x, pool):
        return max((difflib.SequenceMatcher(None, x.lower(), y.lower()).ratio() for y in pool), default=0.0)
    added = [x for x in cb if best(x, ca) < 0.75]
    dropped = [x for x in ca if best(x, cb) < 0.75]
    return added[:12], dropped[:12]


def claim_comparisons(pats, fams):
    """claim 1 (and best-matching independent claims) of every pair of distinct publications in one family group;
    one comparison per publication pair, office documents preferred over export rows; a = earlier publication."""
    P = {p["pid"]: p for p in pats}
    out = []
    for f in fams:
        best = {}
        for m in f["members"]:
            p = P[m]
            if not p["claims"] or not p["primary_number"]:
                continue
            k = p["primary_number"]
            if k not in best or (best[k]["grade"] != "green" and p["grade"] == "green") or (best[k]["grade"] == p["grade"] and len(p["claims"]) > len(best[k]["claims"])):
                best[k] = p
        docs = sorted(best.values(), key=_order)
        for i, a in enumerate(docs):
            for b in docs[i + 1:]:
                sim, added, removed, na, nb = _wdiff(a["claims"][0]["text"], b["claims"][0]["text"])
                ia = [c for c in a["claims"] if c["independent"]]
                ib = [c for c in b["claims"] if c["independent"]]
                pairs = []
                for cb in ib:
                    sc = max(((difflib.SequenceMatcher(None, _clean_claim(ca["text"]).split(), _clean_claim(cb["text"]).split()).ratio(), ca) for ca in ia), default=(0, None), key=lambda x: x[0])
                    if sc[1] is not None:
                        pairs.append({"b_claim": cb["n"], "closest_a_claim": sc[1]["n"], "similarity": round(sc[0], 2),
                                      "a_category": category(sc[1]["text"]), "b_category": category(cb["text"])})
                cl_add, cl_drop = clause_diff(a["claims"][0]["text"], b["claims"][0]["text"])
                out.append({"a": a["pid"], "a_number": a["primary_number"], "b": b["pid"], "b_number": b["primary_number"], "claim": 1,
                            "added_limitation_clauses": cl_add, "dropped_clauses": cl_drop,
                            "similarity": sim, "a_category": category(a["claims"][0]["text"]), "b_category": category(b["claims"][0]["text"]),
                            "same_category": category(a["claims"][0]["text"]).lower() == category(b["claims"][0]["text"]).lower(),
                            "added_in_b": added[:12], "removed_from_a": removed[:12], "a_words": na, "b_words": nb,
                            "independent_claims": {"a": [c["n"] for c in ia], "b": [c["n"] for c in ib]}, "independent_claim_matching": pairs,
                            "a_source": f"{a['source_file']} claim 1 ({a['grade']})", "b_source": f"{b['source_file']} claim 1 ({b['grade']})",
                            "ocr_noise_note": "single-token differences such as split or fused words ('mem brane', 'membranes') are recognition noise, not scope changes",
                            "reading_rule": "a = earlier publication; added_in_b = words only in b; removed_from_a = words only in a. If the claim-1 categories differ, "
                                            "compare b's claim with its closest independent claim in a (independent_claim_matching). State scope changes only from these words; "
                                            "OCR noise words are not scope changes."})
    return out


def category(t):
    t = _clean_claim(t or "")
    m = re.match(r"\s*(?:An?|The)\s+([a-z\- ]{3,40}?)(?:,|\s+compris|\s+for\b|\s+including|\s+having|\s+wherein|:)", t or "", re.I)
    return m.group(1).strip() if m else (t or "")[:40]


def db():
    return S.load_json(PDB, {"patents": [], "papers": [], "links": [], "families": [], "conflicts": [], "status_evidence": [], "claim_comparisons": []})


def cmd_records(a):
    D = db()
    for p in D["patents"][a.frm:a.frm + a.n]:
        print(f"== {p['pid']} [{p['grade']}] {p['source_file']} {p.get('locator', '')}")
        for k, v in list(p["fields"].items())[:22]:
            print(f"   {k}: {str(v)[:180]}")
        print(f"   classification: {p['classification'][:8]}  dates: {p['dates'][:8]}")
        own = [n for n in p["numbers"] if n["role"] in OWN_ROLES]
        print("   own numbers: " + "; ".join(f"{n['normalised']} ({n['type']}; {n['role']}{', OCR-fixed from ' + n['raw'] if n['ocr_corrected'] else ''})" for n in own[:14]))
        cit = [n["normalised"] for n in p["numbers"] if n["role"] == "cited_reference"]
        if cit:
            print(f"   cited references ({len(cit)}): {', '.join(cit[:8])}")


def cmd_number(a):
    q = a.pattern
    hits = find_numbers(q) or find_numbers("US " + q)
    if not hits:
        print("not recognised as a patent number:", q)
        return
    n = hits[0]
    print(f"input {q!r} -> {n['normalised']} ({n['type']})")
    base = base_num(n["normalised"])
    D = db()
    found = False
    for p in D["patents"]:
        for x in p["numbers"]:
            if base_num(x["normalised"]) == base or (("/" in base) and base.replace("US", "") in x["normalised"]):
                found = True
                print(f"  {p['pid']} {p['source_file']}: {x['raw']} as {x['type']} [role {x['role']}] | ...{x['context'][:140]}...")
    if not found:
        print("  absent from all records = not in the supplied corpus; do not infer its data or status")


def cmd_claims(a):
    p = next((p for p in db()["patents"] if p["pid"] == a.rec), None)
    if not p:
        print("unknown record")
        return
    for c in p["claims"][:a.n]:
        tag = " [independent]" if c["independent"] else (" [depends on %s]" % c["depends_on"] if c["independent"] is False else " [?]")
        print(f"{p['pid']} claim {c['n']}{tag}: {c['text'][:900]}")
    print(f"-- {len(p['claims'])} claims; independent: {[c['n'] for c in p['claims'] if c['independent']]}")


def cmd_diff(a):
    P = {p["pid"]: p for p in db()["patents"]}
    ca = next((c for c in P[a.a]["claims"] if c["n"] == a.claim), None)
    cb = next((c for c in P[a.b]["claims"] if c["n"] == a.claim), None)
    if not ca or not cb:
        print("claim missing in one record")
        return
    wa, wb = ca["text"].split(), cb["text"].split()
    sm = difflib.SequenceMatcher(None, wa, wb)
    print(f"claim {a.claim}: {a.a} vs {a.b} similarity {sm.ratio():.2f}")
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "equal":
            print(f"  {op}: [{' '.join(wa[i1:i2])[:200]}] -> [{' '.join(wb[j1:j2])[:200]}]")


def _snip(text, terms, n=170):
    t = S.norm_ws(text or "")
    low = t.lower()
    for term in terms:
        w = re.sub(r"[^\w\s-]", "", str(term)).strip().lower().rstrip("*").split()
        if w:
            i = low.find(w[0])
            if i >= 0:
                a = max(0, i - 60)
                return ("..." if a else "") + t[a:a + n] + ("..." if a + n < len(t) else "")
    return t[:n] + ("..." if len(t) > n else "")


def cmd_topic(a):
    """boolean search over patents and papers; prints hits with the matched terms and an abstract snippet, and near
    misses (records matching some terms, with the terms that block them) so every candidate can be screened."""
    D = db()
    qn = re.sub(r"\b([A-H]\d{2}[A-Z])\s+(\d{1,4}/\d{2,6})", r"\1\2", a.pattern)   # 'A01B 1/00' -> 'A01B1/00'
    node = S.parse_query(qn)
    hits = {"query": a.pattern, "fields_patents": "title, abstract, classification, claims 1-5", "fields_papers": "title, abstract (full text for documents)",
            "patents": [], "papers": [], "near_misses": []}
    near = []
    def one(kind, rid, label, rec, fields):
        tr = []
        ok = S.eval_query(node, rec, fields, tr)
        got = list(dict.fromkeys(t["term"] for t in tr if t.get("hit") and not t.get("negated")))
        if ok:
            hits["patents" if kind == "patent" else "papers"].append(rid)
            print(f"  {kind} {label}\n      matched: {got} | {_snip(rec.get('abstract') or rec.get('title'), got)}")
        elif got:
            miss = list(dict.fromkeys(t["term"] for t in S.blocking_leaves(node, rec, fields)))
            near.append((len(got), f"  near miss {kind} {label}\n      matched {got}; missing {miss} | {_snip(rec.get('abstract') or rec.get('title'), got, 130)}"))
            hits["near_misses"].append({"kind": kind, "id": rid, "matched": got, "missing": miss})
    for p in D["patents"]:
        cls = p["classification"] + [c.replace(" ", "") for c in p["classification"]]
        rec = {"title": p["title"], "abstract": str(p["fields"].get("abstract", "")), "keywords": cls + [" ".join(cls)], "body": " ".join(c["text"] for c in p["claims"][:5])}
        one("patent", p["pid"], f"{p['pid']} {p['primary_number']} | {p['title'][:90]}", rec, ["title", "abstract", "keywords", "body"])
    for x in D["papers"]:
        rec = {"title": x.get("title") or "", "abstract": x.get("abstract") or (S.read_text(os.path.join(S.WORK, "docs", x["doc"] + ".txt"), 8000) if x.get("doc") else ""), "keywords": []}
        rid = x.get("doc") or x.get("rec")
        one("literature", rid, f"{rid} {x.get('doi') or ''} | {str(x.get('title'))[:90]}", rec, ["title", "abstract"])
    for _, line in sorted(near, key=lambda z: -z[0])[:15]:
        print(line)
    print(f"-- {len(hits['patents'])} patents, {len(hits['papers'])} papers of {len(D['patents'])}/{len(D['papers'])} in the corpus; "
          f"{len(near)} near misses (screen them too: a near miss can still be partly relevant)")
    log = S.load_json(TLOG, []) or []
    log = [x for x in log if x.get("query") != a.pattern] + [hits]
    S.save_json(TLOG, log)


def cmd_check(quiet=False):
    D = db()
    if not quiet:
        d_ = os.path.join(S.WORK, "answers")
        S.RL.observe(S.WORK, "patent check", [os.path.join(d_, f) for f in (sorted(os.listdir(d_)) if os.path.isdir(d_) else [])
                                              if f.endswith(".json")] + [ANS, os.path.join(S.WORK, "notes.json")])
    errors, warns, seen = [], [], []
    ans = S.load_json(ANS, None)
    if ans is None and os.path.exists(ANS):
        errors.append("answers.json: invalid JSON, not used")
    elif ans is not None and not isinstance(ans, dict):
        errors.append("answers.json: needs an object at the top level; not used")
    ans = dict(ans) if isinstance(ans, dict) else {}
    for k in ("uncertainties", "not_done", "source_register", "family_links_added"):
        if k in ans and not isinstance(ans[k], list):
            if isinstance(ans[k], str) and k in ("uncertainties", "not_done"):
                ans[k] = [ans[k]]
            else:
                errors.append(f"answers.json: '{k}' must be a list; not used")
                ans[k] = []
    if any(not isinstance(x, dict) for k in ("source_register", "family_links_added") for x in ans.get(k, [])):
        errors.append("answers.json: source_register / family_links_added entries must be objects; the others are not used")
        for k in ("source_register", "family_links_added"):
            ans[k] = [x for x in ans.get(k, []) if isinstance(x, dict)]

    def take(where, q):      # one query element, or {"queries": [...]}; everything that cannot be used is an error
        got = q["queries"] if isinstance(q, dict) and isinstance(q.get("queries"), list) else [q]
        if not got:
            errors.append(f"{where}: no query element, not used")
        for e in got:
            if not isinstance(e, dict) or not e.get("id") or not isinstance(e.get("results", []), list):
                errors.append(f"{where}: a query element needs an 'id' and a 'results' list; this one is not used")
                continue
            e, keep = dict(e), []
            for it in e.get("results", []):
                if not isinstance(it, dict):
                    errors.append(f"{where}: {e['id']}: a result that is not an object is not used")
                    continue
                it = dict(it)
                for k in ("numbers", "quotes"):
                    if k in it and not isinstance(it[k], list):
                        if isinstance(it[k], (str, dict)):
                            it[k] = [it[k]]
                        else:
                            errors.append(f"{where}: {e['id']}: '{k}' must be a list; not used")
                            it[k] = []
                keep.append(it)
            e["results"] = keep
            if any(x["id"] == e["id"] for x in seen):
                warns.append(f"{where}: query id {e['id']} appears twice; the last one is used")
                seen[:] = [x for x in seen if x["id"] != e["id"]]
            seen.append(e)
    if "queries" in ans:
        take("answers.json", {"queries": ans["queries"]} if isinstance(ans["queries"], list) else ans["queries"]) if ans["queries"] != [] else None
    adir = os.path.join(S.WORK, "answers")
    if os.path.isdir(adir):   # one small file per query (preferred: keeps each reply short)
        for fn in sorted(os.listdir(adir)):
            p_ = os.path.join(adir, fn)
            q = S.load_json(p_) if os.path.isfile(p_) else None
            if q is None:
                errors.append(f"answers/{fn}: not a readable JSON file, not used")
            elif isinstance(q, dict) and "queries" not in q and "id" not in q and any(k in q for k in ("source_register", "uncertainties", "not_done", "family_links_added")):
                for k in ("source_register", "uncertainties", "not_done", "family_links_added"):    # answers.json saved in the wrong folder
                    if k in q and not ans.get(k):
                        ans[k] = q[k] if isinstance(q[k], list) else [q[k]]
                warns.append(f"answers/{fn}: holds source_register / uncertainties / not_done; used as answers.json content (its place is /app/work/answers.json)")
            else:
                take(f"answers/{fn}", q)
    ans["queries"] = seen
    alltext = ""
    for fn in os.listdir(os.path.join(S.WORK, "docs")) if os.path.isdir(os.path.join(S.WORK, "docs")) else []:
        alltext += S.read_text(os.path.join(S.WORK, "docs", fn)) + "\n"
    for p in D["patents"]:
        alltext += json.dumps(p["fields"], ensure_ascii=False) + " " + " ".join(c["text"] for c in p["claims"])
    for x in D["papers"]:                                  # bibliographic records: titles, DOIs, venues, authors
        alltext += "\n" + " ".join(str(x.get(k) or "") for k in ("title", "doi", "venue", "year", "authors", "abstract"))
    for x in S.load_json(os.path.join(S.WORK, "records.json"), []) or []:
        if isinstance(x, dict):
            alltext += "\n" + " ".join(str(v) for v in x.values() if isinstance(v, (str, int, float)))
    nalltext = S.norm_ws(alltext).lower()
    digits_all = re.sub(r"\D", "", alltext)
    known_base = {base_num(n["normalised"]) for p in D["patents"] for n in p["numbers"]}
    for q in ans.get("queries", []):
        for item in q.get("results", []):
            for num in item.get("numbers", []):
                if re.match(r"\s*(?:doi:\s*|https?://doi\.org/)?10\.\d{4,9}/", str(num), re.I):    # a DOI, not a patent number
                    if S.norm_doi(str(num)) and S.norm_doi(str(num)).lower() not in nalltext:
                        errors.append(f"{q.get('id')}: DOI {num} does not occur in the supplied material")
                    continue
                hs = find_numbers(str(num)) or find_numbers("US " + str(num))
                nn = hs[0]["normalised"] if hs else str(num)
                if base_num(nn) not in known_base:
                    core = re.sub(r"\D", "", re.sub(r"^[A-Z]{2}", "", str(num).strip().upper()))
                    if len(core) >= 6 and core in digits_all:
                        warns.append(f"{q.get('id')}: number {num} occurs in the material only as its digits (format differs, e.g. spacing or a check digit); quote the printed form")
                    else:
                        errors.append(f"{q.get('id')}: number {num} ({nn}) does not occur in the supplied material")
            for qt in item.get("quotes", []):
                t = S.norm_ws(qt.get("quote", "") if isinstance(qt, dict) else str(qt)).lower()
                if t and not all(part.strip() in nalltext for part in t.split("...") if part.strip()):
                    errors.append(f"{q.get('id')}: quote not verbatim in material: '{t[:80]}'")
            ls = str(item.get("legal_status", ""))
            if ls and not re.search(r"unknown|not (determin|in material|verif)|未知|无法", ls, re.I) and not item.get("legal_status_source"):
                warns.append(f"{q.get('id')}: legal status '{ls[:60]}' without a source/date; current official status is unknown unless a dated official register extract is supplied")
    for r in source_register(D, ans):
        for c in r.get("provenance_conflicts", []):
            warns.append(f"provenance conflict for {r['source']}: {c}")
    pend = sorted({p["source_file"] for p in D["patents"] if p.get("ocr_pending")})
    if pend:
        warns.append(f"OCR not finished for {pend}: claims or fields on those pages may be missing (re-run ingest.py)")
    status = "complete" if ans.get("queries") and not errors else (
        ("partial: kit tables only, no usable analyst answers (see errors)" if errors else "partial: kit tables only, no analyst answers yet")
        if not ans.get("queries") else "complete_with_errors")
    write(D, ans, errors, warns, status, quiet)


def source_register(D, ans):
    reg = []
    for f in sorted({p["source_file"] for p in D["patents"]}):
        ps = [p for p in D["patents"] if p["source_file"] == f]
        if ps[0]["doc"]:
            reg.append({"source": f, "type": "patent office facsimile / document text as supplied", "grade": "green" if f.lower().endswith(".pdf") else "yellow",
                        "version": "the printed publication (kind code on the page); snapshot, no later events", "displayable": "bibliographic data, claims, short quotes with attribution",
                        "limits": "no legal status after the print date; OCR text may contain recognition errors" + (" (OCR pages)" if "OCR" in ps[0]["source_kind"] else "")})
        else:
            reg.append({"source": f, "type": "secondary export / aggregator rows", "grade": "yellow", "version": f"retrieval date: {_export_field(ps[0], ('retrieved', 'exported', 'export_date')) or 'not stated'}",
                        "displayable": "bibliographic fields with attribution", "limits": "status, family and events are the provider's own fields; verify against the office register"})
    pfiles = sorted({x["source_file"] for x in D["papers"] if x.get("source_file")})
    for f in pfiles:
        qi = next((e.get("query_info") or {} for e in S.load_json(os.path.join(S.WORK, "sources.json"), []) or [] if e["file"] == f), {})
        sent = qi.get("query") or ""
        if not sent and isinstance(qi.get("url"), str):
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(qi["url"]).query)
            sent = next((q[k][0] for k in ("query", "query.bibliographic", "query.title", "search", "q", "term") if k in q), "")
        reg.append({"source": f, "query_as_sent": sent or "not recorded in the file", "retrieved": qi.get("retrieved_at") or qi.get("retrieved") or "not stated",
                    "check": "cite these values; report it when another supplied file states them differently",
                    "type": "bibliographic database response / technical literature", "grade": "green" if re.search(r"crossref|europepmc|pubmed|openalex", f, re.I) else "yellow",
                    "version": "response as saved in the material", "displayable": "metadata and abstracts with attribution", "limits": "only the rows saved; no live coverage"})
    for e in S.load_json(os.path.join(S.WORK, "sources.json"), []) or []:
        if e.get("doc_id") and not any(r["source"] == e["file"] for r in reg) and re.search(r"log|access|licen|permission|terms", e["file"], re.I):
            txt = S.read_text(os.path.join(S.WORK, "docs", e["doc_id"] + ".txt"))
            for line in txt.splitlines():
                if re.search(r"log[- ]?in|sign[- ]?in|licen[cs]e|subscri|paywall|credential|confidential|not permitted|no access|denied|forbidden|401|403", line, re.I):
                    reg.append({"source": S.norm_ws(line)[:160], "type": "access-restricted source named in the material", "grade": "red",
                                "displayable": "nothing (not accessed)", "limits": "not accessed; capability lost: its records, status and family data are absent from this result"})
                elif re.search(r"time[d ]?\s?out|rate limit|unreachable|refused|429|50[0-9]|failed", line, re.I):
                    reg.append({"source": S.norm_ws(line)[:160], "type": "source with a failed request in the material", "grade": "not executed",
                                "displayable": "nothing", "limits": "request failed; treated as not executed, not as zero results"})
    # consistency check: text files that describe the same source in other words
    logs = []
    for e in S.load_json(os.path.join(S.WORK, "sources.json"), []) or []:
        if e.get("doc_id") and re.search(r"log|protocol|strategy|notes|readme|search", e["file"], re.I) and not e["file"].lower().endswith(".pdf"):
            logs += [(e["file"], ln) for ln in S.read_text(os.path.join(S.WORK, "docs", e["doc_id"] + ".txt")).splitlines() if ln.strip()]
    for r in reg:
        sent = (r.get("query_as_sent") or "").lower().strip()
        if not sent or sent.startswith("not recorded"):
            continue
        src = re.sub(r"[_\-/.]", " ", r["source"].lower())
        for lf, ln in logs:
            l = ln.lower()
            if not any(w in l for w in ("crossref", "europe pmc", "europepmc", "openalex", "pubmed", "semantic", "scholar") if w in src or w.replace(" ", "") in src):
                continue
            words = set(re.findall(r"[a-z0-9]{3,}", sent))
            lw = set(re.findall(r"[a-z0-9]{3,}", l))
            shared = words & lw
            if len(shared) >= max(2, len(words) // 2) and words - lw:
                r.setdefault("provenance_conflicts", []).append(f"{lf}: '{S.norm_ws(ln)[:160]}' and the saved response describe the query differently")
    seen, uniq = set(), []
    for r in reg:
        k = (r.get("source"), r.get("grade"))
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    reg = uniq
    for r in ans.get("source_register") or []:
        if isinstance(r, dict) and not any(x["source"] == r.get("source") for x in reg):
            reg.append(r)
        elif isinstance(r, dict):
            for x in reg:
                if x["source"] == r.get("source"):
                    x.update({k: v for k, v in r.items() if v})
    return reg


def change_rows(D, ans):
    """change records of this run: OCR repairs, document splits, number / field conflicts and how each was handled"""
    R = S.RL.row
    rows, seen = [], set()
    for p in D["patents"]:
        for n in p["numbers"]:
            if n["ocr_corrected"] and n["role"] in OWN_ROLES and (p["pid"], n["raw"]) not in seen:
                seen.add((p["pid"], n["raw"]))
                rows.append(R("repair", f"{p['pid']} number ({n['role']})", before=n["raw"], after=n["normalised"], reason="OCR character repair; "
                              "flagged for human check", by="kit rule"))
        for x in p["problems"]:
            if "file name" in x:
                rows.append(R("conflict_resolution", f"{p['pid']} document number", before="number in the file name", after=p["primary_number"],
                              reason=x, by="kit rule"))
    for c in D["conflicts"]:
        rows.append(R("conflict_resolution", f"{c['number']}.{c['field']}", before=f"{c['a']}: {c['va']} | {c['b']}: {c['vb']}",
                      after=c.get("handling"), by="kit rule"))
    tl = S.load_json(TLOG, []) or []
    if len(tl) > 1:
        rows.append(R("search_rounds", f"topic searches 1 to {len(tl)}", before=f"first query: {len(tl[0].get('patents') or [])} patents, {len(tl[0].get('papers') or [])} papers",
                      after=f"last query: {len(tl[-1].get('patents') or [])} patents, {len(tl[-1].get('papers') or [])} papers",
                      reason=f"query text changed from {S.RL.clip(tl[0].get('query', ''), 50)} to {S.RL.clip(tl[-1].get('query', ''), 50)}", by="agent", n=len(tl)))
    for x in D.get("notes", []):
        if "segments" in x:
            rows.append(R("split", x.split(":")[0], after=x, by="kit rule"))
    for l in ans.get("family_links_added") or []:
        if isinstance(l, dict):
            rows.append(R("decision_vs_kit", f"family link {l.get('a')} - {l.get('b')}", before="not observed by the kit", after="added by the agent",
                          reason=l.get("basis"), by="agent"))
    return rows


def write(D, ans, errors, warns, status, quiet):
    os.makedirs(S.OUTPUT, exist_ok=True)
    P = {p["pid"]: p for p in D["patents"]}
    with open(os.path.join(S.OUTPUT, "patent_records.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pid", "grade", "source_file", "locator", "primary_number", "own_application", "own_prior_publication", "priority", "related_application",
                    "cited_reference_count", "title", "assignee_or_applicant", "filing_date", "publication_date", "grant_date", "classification", "n_claims", "independent_claims", "problems"])
        for p in D["patents"]:
            def by(role):
                return ";".join(dict.fromkeys(n["normalised"] for n in p["numbers"] if n["role"] == role))
            fl = p["fields"]
            w.writerow([p["pid"], p["grade"], p["source_file"], p.get("locator"), p["primary_number"], by("own_application"), by("own_prior_publication"), by("priority"),
                        by("related_application"), sum(1 for n in p["numbers"] if n["role"] == "cited_reference"), p["title"],
                        fl.get("assignee") or fl.get("applicant") or fl.get("assignee_original") or "", fl.get("filing_date", ""), fl.get("publication_date", ""),
                        fl.get("grant_date", ""), ";".join(p["classification"][:8]), len(p["claims"]), ";".join(str(c["n"]) for c in p["claims"] if c["independent"]),
                        " | ".join(p["problems"])[:300]])
    with open(os.path.join(S.OUTPUT, "family_links.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["a", "a_number", "b", "b_number", "type", "basis", "strength"])
        for l in D["links"] + ans.get("family_links_added", []):
            w.writerow([l.get("a"), (P.get(l.get("a")) or {}).get("primary_number"), l.get("b"), (P.get(l.get("b")) or {}).get("primary_number"), l.get("type", "analyst"), l.get("basis"), l.get("strength")])
    tlog = S.load_json(TLOG, []) or []
    srcreg = source_register(D, ans)
    notes = S.load_json(os.path.join(S.WORK, "notes.json"), {}) or {}
    patents_out = [{"pid": p["pid"], "grade": p["grade"], "source_file": p["source_file"], "locator": p.get("locator"), "primary_number": p["primary_number"],
                    "numbers_by_role": {r: list(dict.fromkeys(n["normalised"] for n in p["numbers"] if n["role"] == r)) for r in OWN_ROLES if any(n["role"] == r for n in p["numbers"])},
                    "number_raw_forms": [{k: n[k] for k in ("normalised", "type", "raw", "role", "ocr_corrected")} for n in p["numbers"] if n["role"] in OWN_ROLES][:20],
                    "cited_references": [n["normalised"] for n in p["numbers"] if n["role"] == "cited_reference"][:30],
                    "title": p["title"], "fields": {k: str(v)[:300] for k, v in p["fields"].items() if k not in ("abstract", "events")},
                    "classification": p["classification"][:12], "independent_claims": [c["n"] for c in p["claims"] if c["independent"]],
                    "n_claims": len(p["claims"]), "claim_1": (p["claims"][0]["text"][:1500] if p["claims"] else "not in material"),
                    "problems": p["problems"], "ocr_pending_pages": p.get("ocr_pending", [])} for p in D["patents"]]
    family_policy = ("family groups are built only from observed links (same application, shared priority, related-application or prior-publication data, "
                     "export family ids); same title or citation is never treated as family; groups are not exhaustive; simple family = same priority set, "
                     "extended = linked through continuation/division or shared priority of any member")
    status_policy = ("current official legal status is not determinable from a static snapshot: reported as unknown, with the last event printed in the office "
                     "document (grant/publication date) and any secondary status attributed to its export and retrieval date")
    sections = {
        "summary": {"kit": KIT, "patent_records": len(D["patents"]), "technical_literature": len(D["papers"]), "family_groups": len(D["families"]),
                    "cross_source_conflicts": len(D["conflicts"]), "queries_answered": len(ans.get("queries", [])), "conclusion": notes.get("conclusion", ""),
                    "legal_status_policy": status_policy, "family_policy": family_policy},
        "results": {"queries": ans.get("queries", []),
                    "kit_tables_note": "compact kit tables below; full kit tables (every number with raw form, fields, cited references, word-level claim diffs, all papers) in /app/output/kit_tables.json",
                    "patents": [{"pid": p["pid"], "grade": p["grade"], "primary_number": p["primary_number"], "numbers_by_role": p["numbers_by_role"], "title": p["title"][:120],
                                 "source_file": p["source_file"], "locator": p.get("locator"), "independent_claims": p["independent_claims"], "problems": p["problems"][:3]} for p in patents_out],
                    "family_groups": D["families"], "legal_status_evidence": D["status_evidence"],
                    "claim_comparisons": [{k: c.get(k) for k in ("a", "b", "a_number", "b_number", "similarity", "a_category", "b_category", "added_limitation_clauses", "dropped_clauses", "independent_claims") if k in c} for c in D["claim_comparisons"]],
                    "topic_searches": tlog,
                    "technical_literature": [{k: x.get(k) for k in ("rec", "title", "year", "doi", "venue", "kind", "source_file", "locator") if x.get(k)} for x in D["papers"]][:40]},
        "evidence": {"source_register": srcreg, "links": D["links"] + ans.get("family_links_added", []), "cross_source_conflicts": D["conflicts"],
                     "number_normalisation": "office code + serial + kind code (US grant US6900017B2; US pre-grant US20100123456A1; WO2005012345A1; US application US12/345678; "
                                             "PCT/US2004/012345; EP application EP12345678); each number carries its role on the page (own number, own application, "
                                             "prior publication, related application, priority, cited reference)",
                     "ocr_repairs": [{"pid": p["pid"], "raw": n["raw"], "normalised": n["normalised"]} for p in D["patents"] for n in p["numbers"] if n["ocr_corrected"] and n["role"] in OWN_ROLES][:30],
                     "recompute": "python3 /skills/weekly-skill/scripts/ingest.py && python3 /skills/weekly-skill/scripts/patent.py build && python3 /skills/weekly-skill/scripts/patent.py check"},
        "status": {"status": status, "errors": errors, "warnings": warns, "access": "only supplied files were used; no paywalled or login-only database was accessed; nothing was uploaded",
                   "not_done": ans.get("not_done", []), "notes": D.get("notes", [])},
        "uncertainties": warns + ([ans["uncertainties"]] if isinstance(ans.get("uncertainties"), (str, dict)) else list(ans.get("uncertainties") or [])) + [f"{c['number']}: {c['field']} differs between {c['a']} ({c['va']}) and {c['b']} ({c['vb']})" for c in D["conflicts"]]
                         + [f"{p['pid']}: {x}" for p in D["patents"] for x in p["problems"]][:20]
                         + ["family groups are limited to links observed in the supplied material", "current legal status of every record is unknown (snapshot)"],
    }
    if notes:
        sections["analyst_notes"] = notes
    S.save_json(os.path.join(S.OUTPUT, "kit_tables.json"), {"kit": KIT, "patents": patents_out, "family_groups": D["families"], "links": D["links"] + ans.get("family_links_added", []),
                                                           "legal_status_evidence": D["status_evidence"], "claim_comparisons": D["claim_comparisons"], "topic_searches": tlog,
                                                           "technical_literature": [{k: v for k, v in x.items() if k != "abstract"} for x in D["papers"]]})
    fam_block = {"family_groups": D["families"], "links": D["links"] + ans.get("family_links_added", []), "policy": family_policy}
    st_block = {"policy": status_policy, "evidence": D["status_evidence"], "per_query": [{"id": q.get("id"), "legal": [{k: it.get(k) for k in ("numbers", "legal_status", "legal_status_source", "last_observed_event")} for it in q.get("results", [])]} for q in ans.get("queries", [])]}
    claim_block = {"comparisons": sections["results"]["claim_comparisons"], "analyst": [f"analyst answer {q.get('id')}: see queries (same result.json), id {q.get('id')}" for q in ans.get("queries", []) if q.get("type") == "claims"]}
    routes = [(("family", "族", "同族"), fam_block),
              (("legal", "法律", "状态核验"), st_block),
              (("claim", "权利要求", "权项"), claim_block),
              (("authori", "licen", "授权", "许可", "source_register"), {"source_register": srcreg})]
    case = S.case_json()
    keys, _ = S.contract_keys(case)
    tops = [("family", r"famil|族", fam_block), ("legal_status", r"legal|法律|status|状态", st_block), ("claims", r"claim|权利要求|权项", claim_block),
            ("source_register", r"authori|licen|授权|许可", {"source_register": srcreg})]
    for k in keys:   # a key that names more than one of these topics gets one block per topic
        kl = str(k).lower()
        got = {n_: b_ for n_, rx_, b_ in tops if re.search(rx_, kl)}
        if len(got) > 1:
            routes.insert(0, ((kl,), got))
    np_ = {}
    for p in D["patents"]:
        np_.setdefault(p["source_file"], []).append(p["pid"])
    S.add_run_records(sections, lambda: change_rows(D, ans), used={f_: "patent records " + ", ".join(v_[:6]) + (f" (+{len(v_) - 6})" if len(v_) > 6 else "")
                                                           for f_, v_ in np_.items()}, budgets=(3000, 4000, 3200))
    res, keys = S.write_result(sections, extra=notes.get("contract_overrides"), routes=routes)
    compact_result()
    md = ["# Patent and technical literature search report\n", f"Kit {KIT}. Corpus: {len(D['patents'])} patent records, {len(D['papers'])} technical literature items "
          "(finite supplied snapshot; no live database).\n", f"Status: {status}\n"]
    if notes.get("conclusion"):
        md.append(f"## Conclusion\n\n{notes['conclusion']}\n")
    md.append("## Patent records (numbers by role)\n")
    md.append("| pid | grade | number | own application | prior publication / related | priority | title | claims (indep.) | source |\n|-|-|-|-|-|-|-|-|-|")
    for p in patents_out:
        r = p["numbers_by_role"]
        md.append(f"| {p['pid']} | {p['grade']} | {p['primary_number']} | {', '.join(r.get('own_application', []))} | {', '.join(r.get('own_prior_publication', []) + r.get('related_application', []))[:80]} | "
                  f"{', '.join(r.get('priority', []))} | {p['title'][:50]} | {p['n_claims']} ({', '.join(map(str, p['independent_claims']))}) | {p['source_file']} |")
    md.append("\n## Family groups (observed links only, not exhaustive)\n")
    for f in D["families"]:
        md.append(f"- {f['group']} {f['publications']} ({f['type']}): " + "; ".join(f["basis"])[:600])
    md.append("\n## Legal-status evidence\n")
    for s in D["status_evidence"]:
        md.append(f"- {s['pid']} {s['number']}: current official status {s['current_official_status']}; " + (s.get("last_observed_event") or s.get("secondary_status") or ""))
    md.append("\n## Claim 1 comparisons (word level, kit)\n")
    for c in D["claim_comparisons"]:
        def real(x):
            w = [t for t in x.split() if len(t.strip(".,;:")) >= 4 and not t.endswith("-")]
            return len(x.split()) >= 4 and len(w) >= 3
        add = [x for x in c["added_in_b"] if real(x)][:6]
        rem = [x for x in c["removed_from_a"] if real(x)][:6]
        md.append(f"- {c['a_number']} -> {c['b_number']}: clauses added in the later claim 1: {c['added_limitation_clauses']}; clauses dropped: {c['dropped_clauses']}")
        md.append(f"  similarity {c['similarity']} ({c['a_category']} -> {c['b_category']}); "
                  f"substantive added phrases {add}; removed phrases {rem}; independent claims {c['independent_claims']} "
                  "(one- and two-word differences omitted here: mostly OCR splits/hyphenation; full lists in result.json)")
    if D["conflicts"]:
        md.append("\n## Cross-source conflicts\n")
        for c in D["conflicts"]:
            md.append(f"- {c['number']} {c['field']}: {c['a']} '{c['va']}' vs {c['b']} '{c['vb']}' -> {c['handling']}")
    md.append("\n## Queries (analyst answers)\n")
    for q in ans.get("queries", []):
        md.append(f"### {q.get('id')} ({q.get('type', '')}): {q.get('query', '')}\n")
        md.append(f"- search strategy: {q.get('strategy', '')}")
        for it in q.get("results", []):
            md.append(f"- {json.dumps(it, ensure_ascii=False)[:900]}")
    md.append("\n## Topic searches (reproducible)\n")
    for t in tlog:
        md.append(f"- `{t['query']}` -> patents {t['patents']}, papers {t['papers'][:15]}")
    md += ["\n## Source register\n"] + [f"- [{s.get('grade')}] {s.get('source')}: {s.get('type')}" + (f"; query as sent: `{s['query_as_sent']}`, retrieved {s.get('retrieved')}" if s.get("query_as_sent") else "")
                                         + f"; displayable: {s.get('displayable')}; limits: {s.get('limits')}" for s in srcreg]
    md += ["\n## Errors\n"] + [f"- {e}" for e in errors] + ["\n## Warnings\n"] + [f"- {x}" for x in warns]
    with open(os.path.join(S.OUTPUT, "patent_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    if not quiet:
        print(f"[check] queries={len(ans.get('queries', []))} errors={len(errors)} warnings={len(warns)}")
        for e in errors[:15]:
            print("  ERROR", e[:200])
        for x in warns[:10]:
            print("  WARN", x[:200])
        print(f"[result] {status}; contract keys {keys}; files result.json patent_report.md patent_records.csv family_links.csv")


def compact_result(limit=120000):
    """drop named sections that a contract key already carries verbatim; then trim bulky detail (the CSV files and
    patent_report.md keep it) until result.json is under ~120 KB."""
    path = os.path.join(S.OUTPUT, "result.json")
    d = S.load_json(path)
    if not isinstance(d, dict):
        return
    case = S.case_json()
    keys, _ = S.contract_keys(case)
    for sec in ("results", "evidence", "status", "summary"):
        if sec in d and sec not in keys:
            for k in keys:
                if k != sec and k in d and d[k] == d[sec]:
                    d[sec] = f"same content as contract key '{k}'"
                    break

    def size():
        return len(json.dumps(d, ensure_ascii=False))

    def walk_trim(x, drop):
        if isinstance(x, dict):
            for k in list(x):
                if k in drop:
                    x[k] = "trimmed for size: see patent_records.csv / patent_report.md"
                else:
                    walk_trim(x[k], drop)
        elif isinstance(x, list):
            for v in x:
                walk_trim(v, drop)
    for drop in (("number_raw_forms", "cited_references"), ("fields",), ("technical_literature",), ("links",)):
        if size() <= limit:
            break
        walk_trim(d, set(drop))
    S.save_json(path, d)
    S.cap_result(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "records", "number", "claims", "diff", "topic", "check"])
    ap.add_argument("pattern", nargs="*")
    ap.add_argument("--rec")
    ap.add_argument("--a")
    ap.add_argument("--b")
    ap.add_argument("--claim", type=int, default=1)
    ap.add_argument("--query")
    ap.add_argument("--from", dest="frm", type=int, default=0)
    ap.add_argument("--n", type=int, default=3)
    a = ap.parse_intermixed_args()
    a.pattern = " ".join(a.pattern) or (a.query or "")
    {"build": cmd_build, "records": lambda: cmd_records(a), "number": lambda: cmd_number(a), "claims": lambda: cmd_claims(a),
     "diff": lambda: cmd_diff(a), "topic": lambda: cmd_topic(a), "check": cmd_check}[a.cmd]()


if __name__ == "__main__":
    main()
