# EXAMPLE ONLY: synthetic minimal example

Everything in this folder is invented for demonstration: `material.json` is a made-up mulch field trial (not a real
paper, all numbers fictional) and `case.json` is a made-up case. It shows the interface only.

- Input: `case.json` + `material.json` (paragraph ids `S01-P001`...).
- Outline written by the agent: `map.outline.md` (HTML comments explain each choice; the parser ignores them).
- Run: `python3 scripts/mmtool.py demo /tmp/mmdemo` (runs `init` + `build` on this folder into /tmp/mmdemo/{work,output}).
- `expected/`: text outputs of that run, marked as example output (result.json, evidence_map.csv, mindmap_report.md,
  mindmap.md). Binary outputs (PNG/PDF/XMIND/...) are produced by the run and not stored here.

The material deliberately contains one text-vs-table claim that no column pair reproduces (logged as a conflict gap)
and two percentages that look suspicious but are exactly reproducible (61.4/52.0 = +18 %, 58.2/52.0 = +12 %).
