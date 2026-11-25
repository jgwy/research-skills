#!/usr/bin/env python3
"""Step 3: deterministic checks of /app/work/plan.json (+ optional qa.json) against the source text and
the work order. Prints ERRORS (must fix) and WARNINGS (fix if cheap). Writes /app/work/plan_check.json
with the verified page of every quote (used by finalize.py for the evidence map).

Usage: python3 check_plan.py [--work /app/work]
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

NO_EVIDENCE_ROLES = {"title", "agenda", "outline", "section", "thanks", "qa", "q&a", "closing", "contact", "transition"}
NUM_TOKEN = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?:\s?%)?")


def find_quote(quote, texts):
    """Return (sid, page) where the normalised quote occurs, else (None, None)."""
    q = C.squash(quote)
    if len(q) < 8:
        return None, None
    for sid, pages in texts.items():
        for i, pg in enumerate(pages, 1):
            if q in C.squash(pg):
                return sid, i
        # quote spanning a page break
        joined = [C.squash(p) for p in pages]
        for i in range(len(joined) - 1):
            if q in joined[i][-600:] + joined[i + 1][:600]:
                return sid, i + 1
    return None, None


def best_partial(quote, texts):
    """Longest prefix of the quote (in words) found in the source, to help the agent fix a near-miss."""
    words = quote.split()
    for n in range(len(words) - 1, 3, -1):
        sid, pg = find_quote(" ".join(words[:n]), texts)
        if sid:
            return f"first {n}/{len(words)} words match {sid} p.{pg}"
    return "no 4-word prefix found in source"


def repair_quote(quote, texts):
    """Near-miss quote (>= 75% of its words match verbatim as a prefix or suffix, >= 8 words): trim to the
    verbatim part. Returns (trimmed, sid, page) or None. Trimming never adds words, so it cannot invent support."""
    words = quote.split()
    if len(words) < 9:
        return None
    for n in range(len(words) - 1, max(7, int(0.75 * len(words))) - 1, -1):
        for cand in (" ".join(words[:n]), " ".join(words[-n:])):
            sid, pg = find_quote(cand, texts)
            if sid:
                return cand, sid, pg
    return None


def numbers_in(s):
    out = []
    for m in NUM_TOKEN.finditer(s or ""):
        t = m.group(0).replace(" ", "")
        core = t.rstrip("%").lstrip("+-")
        if not core or core in {"1", "2", "3", "4", "5", "6", "7", "8", "9", "0"}:
            continue  # small integers (list numbering, "3 steps") are too common to check
        out.append(t)
    return out


def workorder_targets(insp):
    """Pull slide count / duration / language / mode from any JSON in /input and the instruction text."""
    tgt = {}
    for path, obj in (insp.get("jsons") or {}).items():
        for d in C.walk_dicts(obj):
            for k, v in d.items():
                kl = k.lower()
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if re.search(r"slide|page|页", kl) and re.search(r"count|num|total|number|n_|数", kl):
                        tgt.setdefault("slides", int(v))
                    elif re.search(r"minute|duration|time|时长", kl) and "second" not in kl:
                        tgt.setdefault("minutes", float(v))
                    elif re.search(r"second", kl):
                        tgt.setdefault("minutes", float(v) / 60)
                elif isinstance(v, str):
                    if kl in ("mode", "task_mode", "type") and v:
                        tgt.setdefault("mode", v)
                    if kl in ("language", "lang", "locale"):
                        tgt.setdefault("language", v)
    case = C.load_json(insp.get("case_path", "/input/case.json"), {}) or {}
    ti = json.dumps(case.get("task_instruction", ""), ensure_ascii=False)
    m = re.search(r"(\d+(?:\.\d+)?)\s*[- ]?\s*(?:min\b|mins\b|minutes?\b|分钟)", ti, re.I)
    if m:
        tgt.setdefault("minutes", float(m.group(1)))
    m = re.search(r"(?:exactly|total(?:ly)?|严格为|共|总页数[^\d]{0,6})\s*(\d+)\s*(?:slides?|pages?|页|张)", ti, re.I) or \
        re.search(r"(\d+)\s*(?:slides|页幻灯片|页)", ti, re.I)
    if m:
        tgt.setdefault("slides", int(m.group(1)))
    return tgt


def main():
    args = C.parse_args()
    work = Path(args.work)
    insp = C.load_json(work / "inspect.json", {})
    plan, qa = None, {}
    for name in ("plan.json", "qa.json"):
        f = work / name
        if not f.exists():
            if name == "plan.json":
                print("ERROR: /app/work/plan.json missing")
                sys.exit(1)
            continue
        try:
            obj = json.loads(f.read_text(encoding="utf8"))
        except Exception as e:
            print(f"ERROR: {f} is not valid JSON: {e}. Fix that spot (unescaped \" inside a string, trailing comma, missing comma).")
            sys.exit(1)
        if name == "plan.json":
            plan = obj
        else:
            qa = obj or {}
    texts = C.source_texts(insp)
    # optional separate notes file {"1": "...", "2": "..."} merged into plan.json
    nf = C.load_json(work / "notes.json", None)
    if isinstance(nf, dict) and nf:
        for s0 in plan.get("slides", []):
            v = nf.get(str(s0.get("no"))) or nf.get(s0.get("no"))
            if v:
                s0["notes"] = v
        (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf8")
        (work / "notes.json").rename(work / "notes.merged.json")
    # expand evidence ids from find_evidence.py ("E3") into full quote dicts and save them back
    pool = C.load_json(work / "evidence_pool.json", {}) or {}
    expanded = 0
    unknown = []
    for holder in list(plan.get("slides", [])) + list(qa.get("questions") or []):
        evs = holder.get("evidence") or []
        out = []
        for e in evs:
            if isinstance(e, str):
                key = e.strip().split()[0] if e.strip() else e
                if key in pool:
                    out.append(dict(pool[key], id=key)); expanded += 1
                else:
                    unknown.append(e); out.append({"quote": e})
            else:
                out.append(e)
        if evs:
            holder["evidence"] = out
    if expanded:
        (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf8")
        if qa:
            (work / "qa.json").write_text(json.dumps(qa, ensure_ascii=False, indent=1), encoding="utf8")
    src_all = {sid: C.squash("\n".join(p)) for sid, p in texts.items()}
    all_src = "".join(src_all.values())
    src_nums = set()
    for pages in texts.values():
        for t in numbers_in(C.norm("\n".join(pages))):
            v = t.replace(",", "").rstrip("%").lstrip("+-")
            src_nums.add(v)
            if "." in v:
                src_nums.add(v.rstrip("0").rstrip("."))

    def num_ok(t, extra=""):
        v = t.replace(",", "").rstrip("%").lstrip("+-")
        if v in src_nums or ("." in v and v.rstrip("0").rstrip(".") in src_nums):
            return True
        return bool(extra) and re.search(r"(?<![\d.])" + re.escape(v) + r"(?![\d])", extra) is not None
    caps = " ".join(C.squash(c) for s in insp.get("sources", []) for c in s.get("captions", []))
    errors, warns, verified, repaired = [], [], [], []
    meta = plan.get("meta", {})
    slides = plan.get("slides", [])
    tgt = workorder_targets(insp)
    req_n = meta.get("slide_count_required") or tgt.get("slides")
    if tgt.get("slides") and meta.get("slide_count_required") and int(tgt["slides"]) != int(meta["slide_count_required"]):
        errors.append(f"meta.slide_count_required={meta['slide_count_required']} but work order says {tgt['slides']}")
    if req_n and len(slides) != int(req_n):
        errors.append(f"deck has {len(slides)} slides; required total is {req_n}")
    if not req_n:
        warns.append("no fixed slide count found: state the chosen count and why in meta.slide_count_rationale")
    minutes = meta.get("duration_min") or tgt.get("minutes")
    secs = sum(float(s.get("seconds") or 0) for s in slides)
    if minutes:
        if tgt.get("minutes") and meta.get("duration_min") and abs(float(tgt["minutes"]) - float(meta["duration_min"])) > 0.01:
            errors.append(f"meta.duration_min={meta['duration_min']} but work order says {tgt['minutes']}")
        lo, hi = 0.9 * float(minutes) * 60, 1.0 * float(minutes) * 60
        if not (lo <= secs <= hi):
            errors.append(f"sum of slide seconds = {secs:.0f}; must be within [{lo:.0f}, {hi:.0f}] for a {minutes}-min talk (leave no overrun)")
    for key in ("goal", "audience", "storyline"):
        if not meta.get(key):
            errors.append(f"meta.{key} missing")
    if not plan.get("omitted"):
        warns.append("plan.omitted is empty: record what you left out of the talk and why (selection must be reviewable)")
    roles = []
    fig_seen = {}
    en_deck = not str(meta.get("language", "")).lower().startswith(("zh", "cn", "ja", "ko")) and not C.is_cjk(
        " ".join(str(x.get("title", "")) for x in slides))
    for i, s in enumerate(slides, 1):
        tag = f"slide {i}"
        if int(s.get("no", i)) != i:
            errors.append(f"{tag}: 'no' is {s.get('no')}, expected {i}")
        role = str(s.get("role", "")).lower()
        roles.append(role)
        title = s.get("title", "") or ""
        bullets = s.get("bullets") or []
        notes = s.get("notes", "") or ""
        if not title.strip():
            errors.append(f"{tag}: empty title")
        cj = C.is_cjk(title + "".join(bullets))
        if C.text_units(title) > (60 if cj else 95):
            warns.append(f"{tag}: title is long ({len(title)} chars); a headline claim should fit two lines")
        if len(bullets) > 5:
            errors.append(f"{tag}: {len(bullets)} bullets (max 5); move detail to notes")
        for b in bullets:
            if C.text_units(b) > (90 if cj else 130):
                warns.append(f"{tag}: bullet too long ({len(b)} chars): '{b[:40]}...' -> compress to one speakable line")
        if role not in NO_EVIDENCE_ROLES:
            ev = s.get("evidence") or []
            if not ev:
                errors.append(f"{tag} ({role}): no evidence entry; every content slide needs >=1 verbatim quote with location")
            if not s.get("strength"):
                errors.append(f"{tag}: missing strength (strong|moderate|weak|inference)")
            elif str(s["strength"]).lower() not in ("strong", "moderate", "weak", "inference", "n/a"):
                warns.append(f"{tag}: strength '{s['strength']}' not in strong|moderate|weak|inference")
        alltext = (title + " " + " ".join(bullets)).lower()
        if re.search(r"\b(adopt|recommend|should|we propose|next step|plan to|budget)\b|建议|应当|下一步", alltext) and \
                "inference" not in alltext and "推断" not in alltext and str(s.get("strength", "")).lower() != "inference":
            warns.append(f"{tag}: recommendation-like wording; if it is not stated in the source, mark it '[our inference]' and strength 'inference'")
        if en_deck and "推断" in alltext:
            errors.append(f"{tag}: '[推断]' in an English deck: write '[our inference]' (labels follow the talk language)")
        if not notes.strip():
            errors.append(f"{tag}: empty speaker notes")
        elif C.squash(notes) == C.squash(" ".join(bullets)):
            errors.append(f"{tag}: notes repeat the bullets; notes must add the spoken explanation/transition")
        elif C.text_units(notes) < 80 and role not in ("title", "thanks", "closing"):
            warns.append(f"{tag}: notes very short ({len(notes)} chars)")
        if not s.get("seconds"):
            errors.append(f"{tag}: missing seconds")
        # evidence verification
        for j, e in enumerate(s.get("evidence") or [], 1):
            q = e.get("quote", "")
            sid, pg = find_quote(q, texts)
            rec = {"slide": i, "evidence": j, "source": e.get("source"), "claimed_loc": e.get("loc"), "quote": q[:300],
                   "found": bool(sid), "found_source": sid, "found_page": pg}
            if not sid:
                fixed = repair_quote(q, texts)
                if fixed:
                    e["quote"] = fixed[0]
                    sid, pg = fixed[1], fixed[2]
                    rec.update({"quote": fixed[0][:300], "found": True, "found_source": sid, "found_page": pg, "auto_trimmed": True})
                    repaired.append(f"{tag} ev{j}")
            if not sid:
                errors.append(f"{tag} ev{j}: quote not found verbatim in source ({best_partial(q, texts)}): '{q[:70]}'")
            else:
                m = re.search(r"p\.?\s*(\d+)", str(e.get("loc", "")))
                if m and int(m.group(1)) != pg:
                    warns.append(f"{tag} ev{j}: loc says p.{m.group(1)} but quote found on {sid} p.{pg} (finalize uses the verified page)")
            verified.append(rec)
        # numbers on the slide must exist in the source
        ev_text = C.squash(" ".join(e.get("quote", "") for e in s.get("evidence") or []))
        tbl = s.get("table") if isinstance(s.get("table"), dict) else {}
        cells = " ".join(" ".join(str(c) for c in r) for r in ([tbl.get("header") or []] + list(tbl.get("rows") or [])))
        if (tbl or (s.get("figure") or {}).get("ref")) and role not in NO_EVIDENCE_ROLES and len(bullets) < 2:
            errors.append(f"{tag}: a table/figure slide needs 2-4 takeaway bullets beside the visual (what to read off it, the key numbers)")
        ev_norm = C.norm(" ".join(e.get("quote", "") for e in s.get("evidence") or [] if isinstance(e, dict)))
        for t in numbers_in(title + " " + " ".join(bullets) + " " + cells):
            if not num_ok(t, ev_norm):
                errors.append(f"{tag}: number '{t}' on slide not found in source text; copy the exact value or mark it derived in notes and remove from slide")
        vis = title + " " + " ".join(bullets) + " " + cells
        if re.search(r"[\u1d00-\u1dbf\ua700-\ua71f\u2090-\u209c]", vis):
            errors.append(f"{tag}: rare modifier/subscript letters (e.g. ꜀ ᵢ ₐ) render as empty boxes; write Tm or T_m")
        if re.search(r"[A-Za-z]_\{|\^\{?-?\d|\b(?:Delta|sum|sqrt|alpha|beta|epsilon|eps|rho)\b", vis):
            warns.append(f"{tag}: equation in ASCII: write it with unicode symbols (Δ, Σ, ε, ρ, subscripts ₀-₉, superscripts ⁰-⁹)")
        if re.search(r"\b10-\d|\b10\^-?\d|\bH2O\b|\bCO2\b|\d\s?A\b(?!\w)|meV/A\b", vis):
            warns.append(f"{tag}: typography: write 10⁻³, H₂O, CO₂, Å (unicode) instead of 10-3 / H2O / A")
        if role not in NO_EVIDENCE_ROLES and len(bullets) <= 3 and not tbl and not (s.get("figure") or {}).get("ref"):
            warns.append(f"{tag}: text-only slide with <= 3 bullets: add the supporting table/figure or the key numbers (space is unused)")
        # numbers in notes must also be exact source values (no "about 14" for 14.3)
        bad_notes = []
        for t in numbers_in(notes):
            if not num_ok(t, ev_norm):
                bad_notes.append(t)
        if bad_notes:
            errors.append(f"{tag}: numbers in notes not found in source: {bad_notes[:5]}; use exact source values (derived values: show the formula with source numbers)")
        fig = s.get("figure") or {}
        ref = fig.get("ref") if isinstance(fig, dict) else None
        if ref and ref.lower() not in ("none", "n/a"):
            r = C.squash(re.sub(r"(?i)^fig(?:ure)?\.?\s*", "fig", ref))
            num = re.findall(r"\d+", ref)
            if num and not re.search(r"(fig(?:ure)?|table|图|表)\.?" + num[0] + r"\D", caps + " "):
                warns.append(f"{tag}: figure ref '{ref}' not among detected captions; check the number (captions: see digest1)")
            # figure-claim binding: some evidence quote on this slide must cite or caption this figure
            mid = re.search(r"(?i)(?:fig(?:ure)?s?\.?|table|图|表)\s*([A-Z]?\d+|[IVXL]+)\b", ref)
            if mid and role not in NO_EVIDENCE_ROLES:
                fid = mid.group(1)
                kind = r"(?:tables?\.?|表)" if re.match(r"(?i)\s*(table|表)", ref) else r"(?:fig(?:ure)?s?\.?|图)"
                pat = kind + r"\s*(?:[A-Z]?\d+[a-z]?(?:\([a-z]\))?\s*(?:,|and|&|–|-|to)\s*)*" + re.escape(fid) + r"(?![\dA-Za-z])"
                evq = " ".join(e.get("quote", "") for e in s.get("evidence") or [] if isinstance(e, dict))
                if not re.search(pat, C.norm(evq), re.I):
                    errors.append(f"{tag}: shows {ref} but no evidence quote on this slide cites {ref}. Run find_evidence.py "
                                  f"\"{ref}\" and add the sentence that says what {ref} shows (or its caption). If that sentence does not "
                                  f"support this slide's title, move {ref} to the slide whose claim it supports (or drop it)")
            if mid:
                key = re.sub(r"\W", "", ref.lower())
                fig_seen.setdefault(key, []).append(i)
    for key, nos in fig_seen.items():
        if len(nos) > 1:
            warns.append(f"the same figure is shown on slides {nos}: show it once, on the slide whose claim it supports; use the other slide for different evidence")
    # fixed text baked into the template master (e.g. a footer naming a group or occasion) needs a decision
    mtexts = []
    for t0 in (insp.get("templates") or [])[:1] + (insp.get("starting_decks") or [])[:1]:
        if t0 and t0.get("path"):
            mtexts += [b["text"] for b in C.master_fixed_text(t0["path"])[0]
                       if not re.fullmatch(r"[<>#‹›*\d\s]+|Click to.*|单击.*", b["text"])]
    mtexts = list(dict.fromkeys(mtexts))
    tt = meta.get("template_text")
    if mtexts and not (str(tt).lower() == "keep" or isinstance(tt, dict)):
        errors.append(f"the template master shows fixed text {mtexts[:4]} on every slide. Decide: meta.template_text = \"keep\" if it "
                      f"fits this occasion and audience, or {{\"{mtexts[0]}\": \"<text for this talk>\"}} to cover it on each slide "
                      "(slide-level box, master unchanged, recorded)")
    elif isinstance(tt, dict):
        for k in tt:
            if not any(re.sub(r"\s+", " ", k).strip().lower() == re.sub(r"\s+", " ", m).strip().lower() for m in mtexts):
                errors.append(f"meta.template_text key '{k}' is not a master text; master texts: {mtexts[:4]}")
    # narrative order sanity
    if roles and roles[0] not in ("title",):
        warns.append("slide 1 is not role 'title'")
    elif slides:
        t1 = " ".join([slides[0].get("title", "")] + list(slides[0].get("bullets") or []))
        if not re.search(r"et al|,|arXiv|doi|\d{4}", t1):
            warns.append("title slide: add the authors and the venue/year or arXiv/DOI id from the source")
    core = [r for r in roles if r in ("problem", "background", "method", "result", "conclusion")]
    if "result" in core and "method" in core and core.index("result") < core.index("method"):
        warns.append("a result slide comes before the first method slide; make sure the setup is introduced first")
    if not any(r in ("limitation", "discussion", "conclusion") for r in roles):
        warns.append("no limitation/discussion/conclusion slide: the talk must state boundaries of the claims")
    # spoken length must fill the slot (~130 words/min English, ~250 characters/min Chinese)
    if minutes:
        alln = " ".join(str(s.get("notes", "")) for s in slides)
        zh = C.is_cjk(alln)
        amount = len(re.findall(r"[\u4e00-\u9fff]", alln)) if zh else len(alln.split())
        need = float(minutes) * (200 if zh else 130)
        unit = "characters" if zh else "words"
        if amount < 0.5 * need:
            errors.append(f"speaker notes total {amount} {unit}; a {minutes}-min talk needs ~{int(need)} (>= {int(0.75 * need)}): "
                          f"write each slide's notes to fill its seconds (~{'3.3 chars' if zh else '2.2 words'} per second)")
        elif amount < 0.7 * need:
            warns.append(f"speaker notes total {amount} {unit}, below ~{int(0.75 * need)} for {minutes} min; lengthen the key slides' notes")
    if len(slides) >= 6 and not any(r in ("background", "positioning", "related", "prior") for r in roles):
        warns.append("no 'background'/'positioning' slide: name the prior approaches the paper compares itself with and what is new (novelty framing for the audience)")
    if len(slides) >= 8 and not any(r in ("setup", "data", "experiment", "experiments") for r in roles):
        warns.append("no 'setup' slide: for talks >= 8 slides add what was tested (systems/datasets, conditions, sizes, baselines, metrics) with numbers")
    # bibliographic facts (venue, journal) must come from the source, not from memory
    first = C.norm(" ".join((list(texts.values()) or [[""]])[0][:2]))
    venue_re = r"\b(PRL|Phys\.? Rev\.?(?: Lett\.?)?|Nature|Science|NeurIPS|NIPS|ICML|ICLR|CVPR|ICCV|ECCV|ACL|EMNLP|JACS|PNAS|Cell)\b"
    for i, s0 in enumerate(slides, 1):
        blob = " ".join([s0.get("title", ""), " ".join(s0.get("bullets") or []), s0.get("notes", "")])
        for m in re.finditer(venue_re, blob):
            if m.group(1).lower() not in first:
                errors.append(f"slide {i}: venue '{m.group(1)}' is not stated on the source's first pages; cite only what the supplied file shows (e.g. its arXiv id)")
                break
    # the talk must end by answering its goal
    content = [(i, r) for i, r in enumerate(roles, 1) if r not in ("thanks", "qa", "q&a", "closing", "contact")]
    if content and content[-1][1] not in ("conclusion", "takeaway", "summary", "decision", "verdict"):
        errors.append(f"the last content slide (slide {content[-1][0]}, role '{content[-1][1]}') must be the take-away that answers meta.goal "
                      "(role 'conclusion': verdict/contributions, when it applies and when not, key limits with pages)")
    # coverage: every source table/figure caption is used on a slide or listed in omitted
    used = " ".join(C.squash(json.dumps([s.get("figure"), s.get("table"), s.get("title"), s.get("bullets"), s.get("notes")], ensure_ascii=False)) for s in slides)
    used += C.squash(json.dumps(plan.get("omitted", []), ensure_ascii=False))
    missing = []
    for src in insp.get("sources", []):
        for cap in src.get("captions", []):
            m = re.match(r"\s*((?:fig(?:ure)?|table|tab)\.?)\s*([sa]?\d+|[ivxl]+)\b", cap, re.I)
            if not m:
                continue
            num = m.group(2).lower()
            kind = "tab" if m.group(1).lower().startswith("tab") else "fig"
            pat = (r"tab(?:le)?\.?" if kind == "tab" else r"fig(?:ure)?\.?") + re.escape(num) + r"(?![0-9a-z])"
            if not re.search(pat, used) and f"{m.group(1)} {m.group(2)}" not in missing:
                missing.append(f"{m.group(1)} {m.group(2)}")
    if len(missing) > 2:
        errors.insert(0, f"source figures/tables neither used nor listed in omitted: {missing[:12]} -> put each on a slide or add it to plan.omitted with a reason (see <SID>.coverage.md)")
    elif missing:
        warns.insert(0, f"source figures/tables neither used nor listed in omitted: {missing} -> use or add to omitted with a reason")
    # QA
    qs = qa.get("questions") or plan.get("qa") or []
    if len(qs) < 5:
        errors.append(f"qa.json has {len(qs)} questions; prepare >= 6 covering mechanism, data, control/baseline, limitation, scope")
    types = {str(q.get("type", "")).lower() for q in qs}
    if qs and len(types) < 3:
        warns.append(f"QA types too narrow: {sorted(types)}")
    for k, q in enumerate(qs, 1):
        for sref in q.get("slides") or []:
            try:
                if not 1 <= int(sref) <= len(slides):
                    errors.append(f"QA {k}: slide ref {sref} out of range")
            except Exception:
                errors.append(f"QA {k}: slide ref {sref!r} is not a slide number")
        if re.search(r"not (?:report|state|give|provide|mention|disclose)|no (?:information|data) on|未(?:报告|给出|提及)", q.get("answer", ""), re.I):
            hits = []
            for term in (q.get("searched") or []):
                words = [w.lower() for w in re.findall(r"[\w\-]+", str(term)) if len(w) > 2]
                if not words:
                    continue
                for sid0, pgs in texts.items():
                    for pi, pg in enumerate(pgs, 1):
                        flat = re.sub(r"\s+", " ", re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", pg))
                        for sent in re.split(r"(?<=[.!?])\s+", flat):
                            low = sent.lower()
                            if all(w in low for w in words):
                                hits.append(f"[{sid0} p.{pi}] {sent[:200]}")
                                break
                        if len(hits) >= 2:
                            break
            if hits:
                errors.append(f"QA {k}: your own search terms DO match the source, so 'not reported' is wrong: {hits[:2]} -> answer from these sentences")
            elif not q.get("searched"):
                errors.append(f"QA {k}: claims the paper does not report something. Search first (find_evidence.py with 2-3 phrasings, whole PDF incl. supplementary); "
                              "if found, answer with it; if truly absent, add \"searched\": [the terms you searched] to this QA item")
        badq = [t for t in numbers_in(q.get("answer", "")) if not num_ok(t)]
        if badq:
            errors.append(f"QA {k}: numbers in the answer not found in source: {badq[:4]}; use exact values")
        for e in q.get("evidence") or []:
            sid, pg = find_quote(e.get("quote", ""), texts)
            verified.append({"qa": k, "source": e.get("source"), "claimed_loc": e.get("loc"), "quote": e.get("quote", "")[:300],
                             "found": bool(sid), "found_source": sid, "found_page": pg})
            if not sid:
                errors.append(f"QA {k}: evidence quote not found verbatim: '{e.get('quote', '')[:60]}'")
    if repaired:
        (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf8")
        warns.insert(0, f"auto-trimmed near-miss quotes to their verbatim part and saved plan.json: {', '.join(repaired)}")
    if unknown:
        errors.insert(0, f"unknown evidence ids {unknown[:5]}: use ids printed by find_evidence.py or full quote dicts")
    if expanded:
        warns.insert(0, f"expanded {expanded} evidence ids from evidence_pool.json into quotes (plan.json/qa.json saved)")
    res = {"errors": errors, "warnings": warns, "verified": verified, "slides": len(slides), "seconds": secs,
           "targets": tgt, "n_quotes": len(verified), "n_quotes_found": sum(1 for v in verified if v["found"])}
    (work / "plan_check.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf8")
    print(f"PLAN CHECK: {len(slides)} slides, {secs:.0f} s, quotes verified {res['n_quotes_found']}/{res['n_quotes']}, targets {tgt}")
    for e in errors[:25]:
        print("ERROR:", e)
    for w in warns[:12]:
        print("WARN:", w)
    if not errors:
        print("OK: no blocking errors. Next: build_deck.py")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    try:
        main()
    finally:
        _n = C.elapsed_note(__import__("os").environ.get("TALK_WORK", "/app/work"))
        if _n:
            print(_n)
