# Changelog
Issues: open an issue with the check_report.md and the src files that triggered it.

- 1.0.0 (2026-11-03): first release - gp_prep (multi-format extraction, work-order constraints, digest parts,
  early result.json), gp_build (quote/number/attribution/superlative/plan checks, md/docx/html/pdf/png rendering,
  evidence map, plan matrix, result.json), template, checklist, docs, synthetic minimal example.
- 1.1.0 (2026-11-03)
  - SKILL.md frontmatter: description is quoted (an unquoted ": " made YAML fail).
  - Scripts set `sys.dont_write_bytecode` (skill dir stays text-only, works read-only).
  - GP_CASE / GP_WORK / GP_OUT env overrides for the default paths.
  - Number extraction: digits after letters (e.g. "x40.5") are captured; label tokens are still stripped.
  - Size check: ERROR outside an inner band (min*1.03 .. max*0.96) with a cut/add hint.
  - Every build ends with a NEXT line; at ERROR=0 it says to run --final and stop.
  - PNG preview has one deterministic name (proposal_page-1.png); stale previews are removed.
  - Clean markdown no longer leaves a space before CJK punctuation where markers were stripped.
- 1.2.0 (2026-11-03): SIZE error lists every section's count and a proportional target.
- 1.2.1 (2026-11-03): check-report headline counts cited source claims only (inference/plan claims carry no quote);
  defined/unused/inference counts listed alongside. Example outputs regenerated. EVIDENCE.md added.
- 1.3.0 (2026-11-04): proposal_clean.md ends with a compact plan appendix that defines every id (goal-WP-milestone-
  metric-criterion table, unit total, risks, confirmations). @metric needs `criterion:` (METRIC_CRITERION). Goals
  about traceability/evidence chains are rejected (META_GOAL). Innovation = delta beyond the supplied paper. Recipe
  tells the model to write as the domain expert.
- 1.3.1 (2026-11-04): result.json is written before any rendering; previews render only with --final and within a 40 s
  total budget (--render-budget); output_contract may be a dict, a list or a string; recipe forbids reading the
  scripts and calling read_image (text-only model); new synthetic example (field soil moisture).
- 1.3.2 (2026-11-04): rough per-section budget (soft, +/-30%); slimmer appendix (goal ids, milestone months,
  indicator + criterion; labelled as outside the 7-section count).
- 1.4.0 (2026-11-23): source-conflict scan and number-format check
  - gp_prep: the digest gets a "Consistency scan" section listing numbers stated in the abstract/summary that the main
    text never repeats, each with the closest body sentence, so a value that differs between abstract and results is
    recorded as a source conflict (@gap) instead of being copied silently.
  - gp_build: ERROR CN_NUMERAL for source quantities written in Chinese numerals (multiples, shares), which bypassed the
    number check; SIZE hints ask to delete whole low-value sentences instead of compressing prose.
  - SKILL.md: prose rule (complete sentences, paste-ready), conflict handling step, Arabic-digit rule.
