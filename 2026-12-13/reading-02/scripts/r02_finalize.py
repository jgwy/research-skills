#!/usr/bin/env python3
"""Step 3: merge the agent's interpretation into the draft, VERIFY every claim against the material, set an honest
status, and render the human-readable report.

Usage: python3 r02_finalize.py [--work /app/work] [--out /app/output]
Reads WORK/prep.json (from r02_prepare.py) and WORK/interpretation.json (optional; written by the agent).
Writes OUT/result.json, OUT/report.md, OUT/evidence_map.csv, OUT/checks.json. Prints a compact summary with every FAIL.
Re-run after fixing FAILs; it is idempotent (always rebuilds from prep.json + interpretation.json).

Checks per claim: source_id exists; evidence quote is a verbatim substring of the cited paragraph (whitespace/quote/
dash-normalised); every number in the statement is traceable to the evidence, the cited paragraph/table, or a pixel
reading (2% tolerance); basis is one of directly_readable | reasonable_inference | undeterminable | direct_text |
pixel_measurement.
"""
import argparse, csv, json, os, re, sys, time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tablelib as T  # noqa: E402

BASIS = {"directly_readable", "reasonable_inference", "undeterminable", "direct_text", "pixel_measurement"}
NUMTOK = re.compile(r"(?:(?<=^)|(?<=[\s(\[=:,;~<>/]))[-\u2212]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+|\s*[x\u00d7]\s*10\^?[-\u2212]?\d+)?"
                    r"|(?<=[\d.])[eE][-+]?\d+(?!\d)|\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?")


def norm(s):
    s = (s or "").replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-").replace("\u00a0", " ")
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    return " ".join(s.split()).lower()


def nums(s):
    """Numbers in text: handles 3.9e4, 1.014e+05, 3.40x10^5, ranges '9.94-1.014e+05' (the dash is a range, not a
    minus, when it follows a digit), thousands separators and decimal commas."""
    out = []
    t = (s or "").replace("\u2212", "-").replace("\u2013", "-").replace("\u00d7", "x")
    for m in re.finditer(r"(?<![\w.])(-?)(\d+(?:[.,]\d+)*)(?:[eE]([-+]?\d+)|\s*x\s*10\^?(-?\d+))?", t):
        sign, body, e1, e2 = m.groups()
        if sign and m.start() > 0 and (re.match(r"[\d\w)]", t[m.start() - 1]) or t[max(0, m.start() - 1):m.start()] in ("/", "\u00b1")):
            sign = ""  # range dash or the minus of '+/-
        if body.count(",") == 1 and len(body.split(",")[1]) != 3 and "." not in body:
            body = body.replace(",", ".")
        else:
            body = body.replace(",", "")
        try:
            v = float(body)
        except ValueError:
            continue
        ex = e1 or e2
        if ex:
            v *= 10 ** int(ex)
        out.append(-v if sign else v)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work"); ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    t0 = time.time()
    prep = json.load(open(os.path.join(a.work, "prep.json"), encoding="utf-8"))
    res = prep["result"]; zh = prep["zh"]
    L = (lambda z, e: z) if zh else (lambda z, e: e)
    items = {it["paragraph_id"]: it for it in prep["items"]}
    R = res["result"]
    checks = list(R["checks"])

    def check(name, ok, detail=""):
        checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})

    ip = os.path.join(a.work, "interpretation.json")
    interp, interp_err = None, None
    if os.path.exists(ip):
        try:
            interp = json.load(open(ip, encoding="utf-8"))
        except Exception as e:
            interp_err = f"interpretation.json is not valid JSON: {e}"
    check("interpretation.json present and valid", interp is not None, interp_err or ("" if interp else "missing"))

    # pixel values available for tracing numbers in figure claims
    pix_vals, img_files = [], {f["file"] for f in R["figures"]}
    for f in R["figures"]:
        fa_p = os.path.join(a.out, f.get("analysis_dir", ""), "figure_analysis.json")
        if os.path.exists(fa_p):
            txt = open(fa_p, encoding="utf-8").read()
            pix_vals += nums(txt)
        for p in f.get("panels", []):
            for ax in p["axes"].values():
                pix_vals += [v for v in (ax.get("visible_range") or []) if isinstance(v, (int, float))]
    # pixel readings may be quoted rounded to their resolution, or as percentages
    pix_vals_ext = list(pix_vals) + [x * 100 for x in pix_vals if 0 < abs(x) <= 1]
    pix_vals_ext += [round(x, d) for x in pix_vals for d in range(0, 5)]
    table_vals = {}  # parsed cell values incl. ranges, +/- and flattened exponents (3.40·105 -> 3.40e5)
    for t in R["tables"]:
        vs = []
        for r in t.get("parsed_rows", []):
            for c in r.get("cells", []):
                vs += [x for x in (c.get("value"), c.get("plus_minus"), c.get("plus_minus_concise"), c.get("parenthetical")) if isinstance(x, (int, float))]
                vs += list(c.get("value_range") or [])
        table_vals[t["paragraph_id"]] = vs

    claims = [c for c in res["claims"] if c.get("origin") == "r02_prepare"]
    uncert = [u for u in res["uncertainties"]]
    if interp:
        for i, c in enumerate(interp.get("claims", []), 1):
            if not (c.get("statement") or "").strip():
                continue
            c = dict(c); c["origin"] = "agent"; c["claim_id"] = f"M{i:03d}"
            claims.append(c)
        for u in interp.get("uncertainties", []):
            if (u.get("item") or u.get("reason")):
                uncert.append(dict(u, origin="agent"))
        for fi in interp.get("figures", []):
            for f in R["figures"]:
                if f["file"] == fi.get("file") or os.path.basename(f["file"]) == os.path.basename(str(fi.get("file"))):
                    f["interpretation"] = fi
        R["summary"] = interp.get("summary")
        if interp.get("reconstructed_tables"):
            R["reconstructed_tables"] = interp["reconstructed_tables"]

    # ---------------------------------------------------------------- verify claims
    nfail = 0
    for c in claims:
        v = {"source_exists": None, "quote_verbatim": None, "numbers_traced": None, "basis_valid": c.get("basis") in BASIS}
        sid = str(c.get("source_id") or "")
        src_txt = ""
        if sid in items:
            v["source_exists"] = True; src_txt = items[sid]["text"]
        elif sid in img_files or os.path.basename(sid) in {os.path.basename(x) for x in img_files}:
            v["source_exists"] = True
        else:
            v["source_exists"] = False
        ev = c.get("evidence") or ""
        if src_txt and ev:
            whole = norm(ev).strip(' ."\'') in norm(src_txt)
            cellwise = lambda sep: all(norm(p) in norm(src_txt) for p in re.split(sep, ev) if p.strip())
            if whole:
                v["quote_verbatim"] = True
            elif c.get("kind") in ("table_value", "table_structure", "table_insight") or "|" in ev or "\t" in ev or sid in table_vals:
                # table evidence may list cells: each cell must occur verbatim
                v["quote_verbatim"] = cellwise(r"\s*\|\s*|\t") or cellwise(r"\s*[|,;\t]\s*")
                if v["quote_verbatim"]:
                    v["quote_mode"] = "cell-by-cell"
            else:
                q = norm(ev).strip(' ."\'')
                v["quote_verbatim"] = q in norm(src_txt) or all(norm(seg).strip(' ."\'') in norm(src_txt) for seg in re.split(r"\s*(?:\.\.\.|…)\s*", ev) if seg.strip())
        elif c.get("kind") in ("figure_type", "axis_reading") or c.get("basis") == "pixel_measurement":
            v["quote_verbatim"] = None  # pixel evidence, not a text quote
        pool = nums(ev) + nums(src_txt) + nums(json.dumps(c.get("location", {}))) + nums(str(c.get("condition", "")))
        pool += table_vals.get(sid, [])
        # figure-vs-table cross-checks cite the table/text but compare with pixel readings: both pools apply
        if v["source_exists"] and sid in img_files or c.get("basis") == "pixel_measurement" or c.get("kind") in ("figure_type", "axis_reading", "conflict", "comparison", "data_point"):
            pool += pix_vals_ext
        stated = nums(c.get("statement", "")) + ([c["value"]] if isinstance(c.get("value"), (int, float)) else [])
        missing = []
        for x in stated:
            if abs(x) < 1e-12 or any(abs(x - y) <= max(1e-9, 0.02 * abs(y)) for y in pool) or (float(x).is_integer() and 0 < x <= 20):
                continue  # small integers are usually panel/figure/row numbers
            missing.append(x)
        v["numbers_traced"] = not missing
        if missing:
            v["untraced_numbers"] = missing[:8]
        ok = v["source_exists"] and v["basis_valid"] and v["quote_verbatim"] is not False and v["numbers_traced"]
        v["status"] = "verified" if ok else "FAILED"
        c["verification"] = v
        if not ok:
            nfail += 1
    n_agent = sum(1 for c in claims if c["origin"] == "agent")
    check("agent claims added (interpretation)", n_agent >= 3, f"{n_agent} agent claims")
    check("all claims verified (source, verbatim quote, numbers, basis)", nfail == 0, f"{nfail} failed")
    for f in R["figures"]:
        check(f"figure {f['file']} interpreted", bool(f.get("interpretation", {}).get("what_the_image_shows")), "")
    # flattened-table reconstruction: token preservation
    for rt in R.get("reconstructed_tables", []) or []:
        src = T.verbatim_tokens(items.get(rt.get("paragraph_id"), {}).get("text", ""))
        rec = T.verbatim_tokens(" ".join(rt.get("header", [])) + " " + " ".join(" ".join(r) for r in rt.get("rows", [])))
        extra = Counter(rec) - Counter(src)
        cover = 1 - sum((Counter(src) - Counter(rec)).values()) / max(1, len(src))
        check(f"reconstructed table {rt.get('paragraph_id')} preserves tokens", not extra and cover > 0.9,
              f"invented tokens {list(extra)[:6]}, coverage {cover:.0%}")

    # ---------------------------------------------------------------- status
    req_imgs_ok = all(f.get("found") and f.get("analysis_ok") and f.get("sha256_match") is not False for f in R["figures"])
    req_tabs_ok = all(any(t["paragraph_id"] == p and t["n_rows"] > 0 for t in R["tables"]) for p in R["task_scope"]["required_table_ids"])
    interp_ok = interp is not None and all(f.get("interpretation", {}).get("what_the_image_shows") for f in R["figures"])
    if not prep["items"] and not R["figures"]:
        status, why = "insufficient_evidence", L("未找到任何材料或图片", "no material or images found")
    elif any(not f.get("found") for f in R["figures"]) or any(c["result"] == "FAIL" and (("present" in c["check"] and "interpretation" not in c["check"]) or "sha256" in c["check"]) for c in checks):
        status, why = "input_error", L("清单内对象缺失或图片哈希不符（见 checks）；其余对象已尽量解析", "a listed object is missing or an image sha256 mismatches (see checks); the rest was parsed")
    elif req_imgs_ok and req_tabs_ok and interp_ok:
        status, why = "answered", L("清单内全部图片与原表均已完成有边界解析；不可读/未报告项已列入 uncertainties",
                                    "all listed images and tables parsed within stated limits; unreadable/unreported items listed")
    else:
        miss = []
        if not req_imgs_ok: miss.append(L("图片像素分析未完成", "image pixel analysis incomplete"))
        if not req_tabs_ok: miss.append(L("表格未全部解析", "not all tables parsed"))
        if not interp_ok: miss.append(L("图像解释未完成", "figure interpretation missing"))
        status, why = "partial", "; ".join(miss)
    res["status"] = status
    R["status_reason"] = why
    if nfail:
        R["status_reason"] += L(f"；{nfail} 条结论未通过自动核验（见 claims[].verification）", f"; {nfail} claims failed automatic verification")
    R["checks"] = checks
    R["verification_summary"] = {"claims_total": len(claims), "claims_verified": len(claims) - nfail, "claims_failed": nfail,
                                 "quotes_checked": sum(1 for c in claims if c["verification"]["quote_verbatim"] is not None),
                                 "uncertainties": len(uncert)}
    R["run_report"]["finalize_seconds"] = round(time.time() - t0, 1)
    R["change_log"].append({"step": "r02_finalize", "action": f"merged interpretation ({n_agent} agent claims), verified {len(claims)} claims "
                            f"({nfail} failed), status={status}"})
    res["claims"], res["uncertainties"] = claims, uncert
    extra = (interp or {}).get("delivery", {})
    if not isinstance(extra, dict):
        extra = {}
    reserved = {"case_id", "status", "result", "claims", "uncertainties"}
    for k in prep["contract_keys"]:
        if k not in reserved and k in extra:
            res[k] = extra[k]
        res.setdefault(k, None)
    missing = [k for k in prep["contract_keys"] if res.get(k) is None]
    if missing:
        res["status"] = "partial"
        uncert.append({"type":"incomplete_contract","reason":"Missing case-specific fields: " + ", ".join(missing)})
        print("Fill interpretation.json delivery fields:", ", ".join(missing))
    json.dump(res, open(os.path.join(a.out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(checks, open(os.path.join(a.out, "checks.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "evidence_map.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["claim_id", "kind", "basis", "source_id", "location", "evidence", "statement", "verification"])
        for c in claims:
            w.writerow([c["claim_id"], c.get("kind"), c.get("basis"), c.get("source_id"), json.dumps(c.get("location"), ensure_ascii=False),
                        c.get("evidence"), c.get("statement"), c["verification"]["status"]])
    open(os.path.join(a.out, "report.md"), "w", encoding="utf-8").write(render(res, L))
    fails = [c for c in checks if c["result"] == "FAIL"]
    print(f"status={status} | {why}")
    print(f"claims {len(claims)} (agent {n_agent}), verified {len(claims) - nfail}, failed {nfail}; uncertainties {len(uncert)}")
    for c in claims:
        if c["verification"]["status"] == "FAILED":
            vv = c["verification"]
            print(f"  FAILED {c['claim_id']} src={c.get('source_id')} exists={vv['source_exists']} quote={vv['quote_verbatim']} "
                  f"numbers={vv.get('untraced_numbers', 'ok')} basis={vv['basis_valid']} :: {str(c.get('statement'))[:90]}")
    print(f"checks {len(checks) - len(fails)}/{len(checks)} PASS" + ("; FAIL: " + "; ".join(c["check"] for c in fails) if fails else ""))
    print(f"wrote {a.out}/result.json, report.md, evidence_map.csv, checks.json")
    if nfail == 0 and status in ("answered", "input_error", "insufficient_evidence"):
        print("DONE - deliverables complete and verified. Stop now: reply with a 3-line summary, no further tool calls.")
    elif nfail:
        print("NEXT: fix or delete the FAILED claims in interpretation.json (one edit), then re-run this script once.")


def round_res(v, res, scale=None):
    """Round a pixel reading to its resolution (log axes: 3 significant digits)."""
    import math
    if v is None:
        return "-"
    if scale == "log10" or not res or res <= 0:
        return f"{v:.3g}"
    d = max(0, min(6, -int(math.floor(math.log10(res)))))
    return f"{v:.{d}f}"


def md_table(header, rows):
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    out = ["| " + " | ".join(esc(h) for h in header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def render(res, L):
    R = res["result"]
    o = [f"# {L('科研图表解析报告', 'Figure and table reading report')} - {res['case_id']}", "",
         f"**status**: `{res['status']}` - {R.get('status_reason')}", ""]
    if R.get("summary"):
        o += [f"## {L('摘要', 'Summary')}", R["summary"], ""]
    o += [f"## {L('读取路径', 'Reading path')}", R["reading_path"], ""]
    for f in R["figures"]:
        o += [f"## {L('图片', 'Image')} {f['file']}", f"- sha256 {L('匹配', 'match')}: {f.get('sha256_match')}; "
              f"{L('像素判定', 'pixel verdict')}: **{f.get('pixel_verdict')}** ({f.get('verdict_basis')})",
              f"- {L('图注', 'caption')}: {f['caption']['paragraph_id'] + ' - ' + f['caption']['text'][:400] if f.get('caption') else L('未找到', 'not found')}",
              f"- {L('正文提及', 'body mentions')}: {[m['paragraph_id'] for m in f.get('body_mentions', [])]}",
              f"- {L('审计叠加图', 'audit overlay')}: `{f.get('analysis_dir')}/overlay.png`; digest `{f.get('analysis_dir')}/figure_digest.md`"]
        it = f.get("interpretation") or {}
        if it.get("what_the_image_shows"):
            o.append(f"- {L('图像内容', 'content')}: {it['what_the_image_shows']}")
        if it.get("not_applicable"):
            o.append(f"- {L('不适用的定量要素', 'quantitative elements not applicable')}: {it['not_applicable']}")
        rows = []
        for p in f.get("panels", []):
            for ax, d in p["axes"].items():
                rows.append([p["panel_id"], ax, d.get("scale") or "-", (f"{round_res(d['visible_range'][0], d.get('resolution_per_px'), d.get('scale'))} - {round_res(d['visible_range'][1], d.get('resolution_per_px'), d.get('scale'))}" if d.get("visible_range") else "-"),
                             ", ".join(d.get("tick_labels") or []) or "-", d.get("title_ocr") or "-", d.get("unit_ocr_guess") or L("未识别", "not read"),
                             f"{d['resolution_per_px']:.3g}" if d.get("resolution_per_px") else "-", d.get("note") or d.get("warning") or ""])
        if rows:
            o += ["", md_table([L("子图", "panel"), L("轴", "axis"), L("刻度类型", "scale"), L("可见范围", "range"), L("刻度标签", "tick labels"),
                                L("轴标题OCR", "title OCR"), L("单位", "unit"), L("每像素分辨率", "per px"), L("备注", "note")], rows)]
        srows = []
        for p in f.get("panels", []):
            for s in p.get("series", []):
                g = lambda r, k: f"{r[k]:.4g}" if isinstance(r.get(k), (int, float)) else "-"
                srows.append([s["series_id"], s["colour_group"], ", ".join(s.get("legend_label_by_colour") or []) or (s.get("label_near_end") or "-"),
                              f"({g(s['start'], 'x')}, {g(s['start'], 'y')})", f"({g(s['end'], 'x')}, {g(s['end'], 'y')})",
                              f"({g(s['extrema']['max_y_point'], 'x')}, {g(s['extrema']['max_y_point'], 'y')})", s["csv"]])
        if srows:
            o += ["", f"{L('像素数字化序列（近似值，误差见 CSV 的 *_err 列）', 'Digitised series (approximate; errors in *_err columns)')}:", "",
                  md_table(["id", L("颜色", "colour"), L("图例/标签", "legend/label"), L("起点", "start"), L("终点", "end"), L("最高点", "max-y point"), "csv"], srows)]
        drows = []
        for p in f.get("panels", []):
            for b in p.get("bars", []):
                eb = b.get("error_bar") or {}
                lab = ", ".join(b.get("legend_label_by_colour") or []) or (b.get("category_label_ocr") or "-")
                drows.append([p["panel_id"], L("柱", "bar"), lab, "-", f"{b['value_at_top']:.4g} ± {b['value_err']:.2g}" if b.get("value_at_top") is not None else "-",
                              f"{eb['lower_end']:.4g} – {eb['upper_end']:.4g}" if eb.get("upper_end") is not None else L("未检出", "none found"),
                              f"top_px {b['top_px']}, x_px {b['x_px_span']}"])
            matched = any(q.get("legend_label_by_colour") for q in p.get("series", [])) or bool(p.get("bars"))
            for s_ in p.get("series", []):
                lab = ", ".join(s_.get("legend_label_by_colour") or []) or "-"
                if matched and lab == "-" and s_["colour_group"] == "dark":
                    continue  # outline/edge traces of coloured curves or bars
                for r in s_.get("y_at_x_tick_labels") or []:
                    drows.append([p["panel_id"], s_["series_id"], lab, f"{r['x']:.4g}" if isinstance(r["x"], (int, float)) else str(r["x"]),
                                  f"{r['y']:.4g} ± {r['y_err']:.2g}", "-", f"px ({r['x_px']}, {r['y_px']})"])
        if drows:
            o += ["", f"{L('提取数据（像素读数，近似；误差线类型图中不可读）', 'Extracted data (pixel readings, approximate; error-bar type is not in the image)')}: "
                  f"{', '.join(f.get('data_points_csv') or [])}", "",
                  md_table([L("子图", "panel"), L("对象", "object"), L("图例/类别", "legend/category"), "x", "y", L("误差线", "error bar"), L("像素位置", "pixel location")], drows[:80])]
        o.append("")
    for t in R["tables"]:
        o += [f"## {t.get('label') or t['paragraph_id']} ({t['paragraph_id']}) - {t.get('caption') or ''}", ""]
        rows = []
        for r in t["parsed_rows"]:
            if r.get("is_group_header"):
                rows.append([f"**{r['row_label']}**"] + [""] * (len(t["header"]) - 1))
            else:
                rows.append([c["raw"] for c in r["cells"]])
        o.append(md_table(t["header"], rows) if t["header"] else "(structure not recovered)")
        o.append("")
        o.append(f"{L('列单位', 'column units')}: " + "; ".join(f"{c['header_verbatim']} -> {c['unit'] or L('未标注', 'not stated')}" for c in t["columns"]))
        if t.get("footnotes"):
            o.append(f"{L('表注', 'footnotes')}: " + " ".join(t["footnotes"]))
        for pc in t.get("percent_crosschecks", []):
            if pc["candidate_cell_pairs"]:
                h = pc["candidate_cell_pairs"][0]
                o.append(f"- {L('正文百分比核对', 'text % check')} {pc['paragraph_id']}: '{pc['percent_in_text']}' ~ {h.get('from', {}).get('raw')} -> "
                         f"{h.get('to', {}).get('raw')} ({h.get('computed_percent')}%) [{L('候选，非唯一', 'candidate')}]")
        o.append(f"CSV: `{t['csv']}`")
        o.append("")
    o += [f"## {L('关键结论与证据', 'Claims and evidence')}", "",
          md_table(["id", "kind", "basis", L("结论", "statement"), L("证据", "evidence"), L("来源/位置", "source/location"), L("核验", "check")],
                   [[c["claim_id"], c.get("kind"), c.get("basis"), c.get("statement"), (c.get("evidence") or "")[:160],
                     f"{c.get('source_id')} {json.dumps(c.get('location'), ensure_ascii=False)[:80]}", c["verification"]["status"]]
                    for c in res["claims"]]), ""]
    o += [f"## {L('未提供图片的图（仅图注，列为缺口）', 'Figures with caption only (gaps)')}", ""]
    o += [f"- {g['figure']} ({g['caption_paragraph_id']}): {g['caption_excerpt']}" for g in R["unprovided_figures"]] or ["-"]
    o += ["", f"## {L('不确定性与人工复核', 'Uncertainties and human review')}", ""]
    o += [f"- [{u.get('type')}] {u.get('item')}: {u.get('reason')}" for u in res["uncertainties"]]
    o += ["", f"## {L('自动检查', 'Automatic checks')}", ""] + [f"- {c['result']} {c['check']} {c.get('detail', '')}" for c in R["checks"]]
    o += ["", f"## {L('变更记录', 'Change log')}", ""] + [f"- {x.get('step')}: {x.get('action')}" for x in R["change_log"]]
    return "\n".join(o) + "\n"


if __name__ == "__main__":
    main()
