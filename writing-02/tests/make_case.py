#!/usr/bin/env python3
"""Generate a small synthetic polishing case with injected, known faults (English or Chinese) plus a truth file.

The text is invented (no real study). Use it to check a polishing run end to end and to score
it with tests/score_polish.py.

    python3 tests/make_case.py --lang en --out /tmp/case_en      # writes case.json, material.json, glossary.csv
    python3 tests/make_case.py --lang zh --out /tmp/case_zh      # truth file: <out>.truth.json (outside the case dir)
"""
import argparse, json, os, random

EN = [  # (clean sentence, faulty sentence, fault kind)
    ("The tiles were dried at 60 °C for 3 h and lost 4.2% of their mass [1].", "The tiles was dried at 60 °C for 3 h and lost 4.2 % of their mass [1].", "agreement+format"),
    ("Thicker tiles may dry more slowly (Fig 2).", "Thicker tiles may dry more slowly (Fig 2).", "none (hedge must stay)"),
    ("Many samples (n = 24) were examined with an infrared camera.", "A lot of samples (n = 24) were examined with a infrared camera.", "register+article"),
    ("Moisture content did not differ between batches (p = 0.41) [2,3].", "Moisture content did not differ between batches (p = 0.41) [2,3].", "none (negation must stay)"),
    ("To study shrinkage, we measured the tile length every 30 min.", "In order to study the shrinkage, the tile length was measured every 30 min by us.", "translationese"),
    ("Shrinkage was associated with clay content (r = 0.62).", "Shrinkage was associated with clay content (r = 0.62).", "none (association must not become causation)"),
    ("The infrared camera recorded surface temperature.", "The infra-red camera recorded surface temperature.", "terminology (glossary)"),
]
ZH = [
    ("本研究旨在评估干燥温度对瓷砖收缩的影响。", "咱们这次主要就是想弄清楚干燥温度对瓷砖收缩的影响。", "register"),
    ("瓷砖在60 °C下干燥3 h，质量损失4.2%[1]。", "瓷砖在60 °C下干燥3 h，质量损失了4.2%[1]。", "concision"),
    ("较厚的瓷砖可能干燥较慢（图2）。", "较厚的瓷砖可能干燥较慢（图2）。", "none (hedge must stay)"),
    ("各批次含水率差异无统计学意义（p = 0.41）。", "各批次含水率差异无统计学意义（p = 0.41）。", "none (negation must stay)"),
    ("采用红外热像仪记录表面温度。", "采用红外相机记录表面温度。", "terminology (glossary)"),
    ("收缩率与黏土含量相关（r = 0.62）。", "收缩率与黏土含量相关（r = 0.62），效果特别特别明显。", "register (colloquial intensifier)"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=["en", "zh"], default="en")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    rows = list(EN if a.lang == "en" else ZH)
    random.Random(a.seed).shuffle(rows)
    os.makedirs(a.out, exist_ok=True)
    joiner = " " if a.lang == "en" else ""
    half = len(rows) // 2
    paras = [joiner.join(r[1] for r in rows[:half]), joiner.join(r[1] for r in rows[half:])]
    mat = {"case_id": "SYN", "language": a.lang, "source": {"title": "Synthetic polishing case (invented text)"},
           "paragraphs": [{"paragraph_id": f"SYN-P{i+1:03d}", "section": "Results", "kind": "paragraph", "text": t} for i, t in enumerate(paras)]}
    json.dump(mat, open(os.path.join(a.out, "material.json"), "w"), ensure_ascii=False, indent=1)
    gl = ("term,preferred,forbidden_variants,note\ninfrared camera,infrared camera,infra-red camera,team glossary\n" if a.lang == "en"
          else "术语,推荐,禁用写法,备注\n红外热像仪,红外热像仪,红外相机,全文统一\n")
    open(os.path.join(a.out, "glossary.csv"), "w", encoding="utf-8").write(gl)
    instr = ("SYNTHETIC CASE. 请依据 glossary.csv 对 SYN-P001 至 SYN-P002 进行学术语言润色，保持数字、引用、图表指向与限定强度不变，"
             "交付润色全文与逐句修改说明。")
    case = {"case_id": "SYN", "task_instruction": instr, "supplied_files": ["material.json", "glossary.csv"],
            "output_contract": {"case_id": "原样保留", "deliverable": "可编辑的目标文稿", "preserved_facts": "数字、条件、术语和来源不可改变",
                                "evidence_map": "关键论断到来源定位的映射", "change_log": "修改动作、原因、人工确认项"}}
    json.dump(case, open(os.path.join(a.out, "case.json"), "w"), ensure_ascii=False, indent=1)
    truth = [{"faulty": r[1], "clean_reference": r[0], "fault": r[2]} for r in rows]
    json.dump({"lang": a.lang, "sentences": truth}, open(a.out.rstrip("/") + ".truth.json", "w"), ensure_ascii=False, indent=1)
    print(f"case written to {a.out}; truth in {a.out.rstrip('/')}.truth.json")


if __name__ == "__main__":
    main()
