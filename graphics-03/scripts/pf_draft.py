"""pf_draft: deterministic first draft of a figure spec from the case text (keyword heuristics, no model calls).

Given entity names (from the workorder or the command line), finds the sentences that mention them, guesses entity
type and compartment from nearby words, and proposes typed edges from the verb between two mentioned entities
("A phosphorylates B", "B is inhibited by A", "A may activate B" -> dashed). Every proposal carries the exact
sentence it came from. It is a draft: the agent must confirm or fix each item against its quote."""
import json
import os
import re

VERBS = [  # (regex on the text between two mentions, edge type) - first match wins, order matters
    (r"dephosphorylat", "dephosphorylation"), (r"phosphorylat", "phosphorylation"),
    (r"deubiquitinat|removes? ubiquitin", "deubiquitination"), (r"ubiquitinat", "ubiquitination"),
    (r"hydroxylat", "hydroxylation"), (r"acetylat", "acetylation"), (r"methylat", "methylation"),
    (r"sumoylat", "sumoylation"), (r"cleav", "cleavage"), (r"degrad", "degradation"),
    (r"transcription of|expression of|transcriptional(ly)? activat|induces? (the )?(transcription|expression)", "transcription"),
    (r"represses|transcriptional(ly)? repress", "repression"),
    (r"inhibit|suppress|block|antagoni|attenuat|prevent|limits|sequester|inactivat", "inhibition"),
    (r"recruit", "recruitment"), (r"translocat|import|export|shuttl|moves? (in)?to", "translocation"),
    (r"secret|releas", "secretion"), (r"catalys|cataly[sz]", "catalysis"), (r"convert|produc|generat", "conversion"),
    (r"bind|bound|complex with|forms? a complex|interact|dimeri|associat", "binding"),
    (r"activat|stimulat|promot|induc|enhanc|trigger|drives?", "activation"),
]
HEDGE = r"\b(may|might|could|possibly|suggest|putative|proposed|presumably|likely|indirect)"
NEG = r"\b(not|no|neither|nor|fails? to|did not|does not)\b"
TYPE_HINTS = [
    (r"\breceptor|channel|transporter\b", "receptor"), (r"\bligand|cytokine|hormone|growth factor\b", "ligand"),
    (r"\bgene\b|\bpromoter\b|transcription of", "gene"), (r"\bmRNA|microRNA|miRNA|lncRNA\b", "rna"),
    (r"\binhibitor\b|\bdrug\b|\bcompound\b|\bagonist\b|\bantagonist\b", "drug"),
    (r"\bcomplex\b|heterodimer|holoenzyme", "complex"), (r"\bfamily\b|paralog|isoforms", "family"),
    (r"\bion\b|\bROS\b|metabolite|Ca2\+|\bATP\b|\bcAMP\b|lipid", "small_molecule"),
    (r"\bkinase|phosphatase|ligase|adaptor|transcription factor|protein|enzyme|GTPase|deubiquitinase", "protein"),
]


def sentences(sources):
    out = []
    for f, txt in sources.items():
        if f.endswith((".json", ".csv", ".tsv", "task.md", ".svg", ".xml", ".drawio")):
            continue
        page = 1
        for ptxt in txt.split("\f"):
            flat = re.sub(r"-\n(?=[a-z])", "", ptxt)
            flat = re.sub(r"\s+", " ", flat)
            for s_ in re.split(r"(?<=[.;!?])\s+(?=[A-Z0-9(])", flat):
                s_ = s_.strip()
                if len(s_) > 12:
                    out.append((f, page, s_))
            page += 1
    return out


def variants(name):
    v = {name}
    v.add(name.replace("-", "")), v.add(name.replace("-", " "))
    greek = {"α": "alpha", "β": "beta", "γ": "gamma", "κ": "kappa", "δ": "delta"}
    for g, w in greek.items():
        if g in name:
            v.add(name.replace(g, w)), v.add(name.replace(g, ""))
    return [x for x in v if x]


def find_mentions(sent, names):
    hits = []
    for n in names:
        for v in variants(n):
            for m in re.finditer(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(v), sent):
                hits.append((m.start(), m.end(), n))
    hits.sort()
    keep, last = [], -1
    for h in hits:  # drop overlapping (longest first at same start)
        if h[0] >= last:
            keep.append(h)
            last = h[1]
    return keep


def clause(sent, a, b):
    words = sent.split()
    return sent if len(words) <= 30 else sent[max(0, a - 80):b + 80].strip()


def draft(sources, names, workorder=None):
    sents = sentences(sources)
    ents, edges, seen = [], [], set()
    ids = {}
    for n in names:
        nid = re.sub(r"[^A-Za-z0-9_.:-]+", "_", n).strip("_") or "E%d" % len(ids)
        while nid in ids.values():
            nid += "_2"
        ids[n] = nid
        cands = [(f, p, s) for f, p, s in sents if find_mentions(s, [n]) and not re.match(r"(Figure \d)", s)]
        rich = [c for c in cands if any(re.search(rx, c[2], re.I) for rx, _ in VERBS)]
        mention = (rich or cands or [None])[0]
        etype, comp, q, src = "protein", "cytoplasm", None, None
        if mention:
            f, p, s_ = mention
            m = find_mentions(s_, [n])[0]
            before = " ".join(s_[:m[0]].split()[-4:])
            after = s_[m[1]:m[1] + 40]
            appos = re.match(r"\s*(,|\()\s*(a|an|the)\s+([^,;)]{0,30})", after)
            for ctx in (before, appos.group(3) if appos else ""):
                t = next((t for rx, t in TYPE_HINTS if re.search(rx, ctx, re.I)), None)
                if t:
                    etype = t
                    break
            q = clause(s_, m[0], m[1])
            src = {"file": f, "locator": "p%d" % p, "quote": q}
        else:
            src = {"basis": "workorder", "locator": "named in workorder; not found in source text - verify or drop"}
        comp = {"receptor": "membrane", "ligand": "extracellular", "gene": "nucleus"}.get(etype, "cytoplasm")
        if mention and re.search(r"(in|into|to) the nucle", mention[2], re.I) and etype not in ("receptor", "ligand"):
            comp = "nucleus"
        ents.append({"id": nid, "label": n, "type": etype, "compartment": comp, "source": src,
                     "_draft": "type/compartment guessed from words near the first mention"})
    for f, p, s_ in sents:
        ms = find_mentions(s_, names)
        for i in range(len(ms)):
            for j in range(i + 1, min(i + 3, len(ms))):
                a, b = ms[i], ms[j]
                if a[2] == b[2]:
                    continue
                between = s_[a[1]:b[0]]
                if len(between.split()) > 8 or re.search(r"[;:]", between):
                    continue
                typ = next((t for rx, t in VERBS if re.search(rx, between, re.I)), None)
                if not typ:
                    continue
                src_, dst = a[2], b[2]
                if re.search(r"\b(is|are|was|were|being|been|gets?)\b(\s+\w+)?\s+\w+ed\s+by(\s+the)?\s*$|\bby(\s+the)?\s*$", between, re.I):
                    src_, dst = dst, src_
                key = (src_, dst, typ)
                if key in seen:
                    continue
                seen.add(key)
                e = {"id": "e%d" % (len(edges) + 1), "from": ids[src_], "to": ids[dst], "type": typ,
                     "source": {"file": f, "locator": "p%d" % p, "quote": clause(s_, a[0], b[1])},
                     "_draft": "verb '%s' between mentions" % re.sub(r"\s+", " ", between.strip())[:60]}
                if re.search(HEDGE, s_, re.I):
                    e["evidence"] = "proposed"
                if re.search(NEG, between, re.I):
                    e["_draft"] += "; NEGATION nearby - probably drop"
                edges.append(e)
    return ents, edges


def workorder_names(wo):
    names = []

    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, k.lower())
        elif isinstance(x, list):
            if any(t in key for t in ("element", "entit", "node", "molecule", "gene", "protein", "required")) and \
                    all(isinstance(i, str) for i in x):
                names.extend(i for i in x if len(i.split()) <= 3 and not re.search(r"->|\b(binds|inhibits|activates)\b", i))
            else:
                for i in x:
                    walk(i, key)
    walk(wo)
    return list(dict.fromkeys(names))
