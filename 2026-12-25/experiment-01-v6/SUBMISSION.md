# Submission Notes — `experiment-plan-generator` 6.0.0

## 好任务 (Why this problem matters)

Converting a research goal, scientific source, resource/price/booking contract, finite parameter domains, and versioned candidate drafts into an executable, schedulable experiment plan is a high-frequency scientific bottleneck. Generic responses restate the goal and list textbook phases without operational variable definitions, confounder-matched controls, equipment/window bounds, verified arithmetic, statistical power, or concrete retry/fallback decision gates.

This Skill addresses source-grounded `generate_and_revise_plan` cases by encoding the full contract, computing deterministic ledgers and schedules, checking all candidate versions (`V1`, `V2`, `V3`) against `FINAL` on the same bill of materials, and surfacing missing inputs and unconfirmed assumptions instead of fabricating them.

## 好作品 (How it works, I/O, and boundaries)

- **Trigger & entry**: `SKILL.md` (`name: experiment-plan-generator`), pure UTF-8 text package, stdlib Python 3.8+ (optional PyMuPDF/`pdftotext`, `openpyxl`, `scipy` for `.mat`, `pandoc`/LibreOffice for HTML/PDF preview; clean fallbacks when absent).
- **Workflow**:
  1. `scripts/exp_prepare.py`: extracts PDF/DOCX/XLSX/CSV/JSON/MD/MAT inputs with stable locators (`pN`, `Ln`, `sheet!Rn`, JSON path) and writes an immediate draft `result.json`.
  2. `scripts/exp_find.py`: targeted keyword/page search over extracted text.
  3. `scripts/plan_calc.py` (+ `scripts/bookings.py`): deterministic cost/time/domain/constraint ledger supporting multi-file model merging (`model_*.json`), minimum-makespan joint booking (`exclusive`, `windows`, `units`, `hold_during_wait`, `critical_path` recovery, conflict diagnosis), per-day capacity (`max_per_day`), bill-of-materials parity across versions, missing-price lower-bound flagging (`<10%` headroom warning), **failure-chain analysis** (transitive downstream-blocked steps and 1x retry impact vs hard deadline), relaxation hints, weighted sensitivity comparison (when requested), feasible-grid search / Pareto front, and **multi-version `plan_diff`** (exact cost/makespan/labor/parameter deltas vs `FINAL` and cost-time Pareto status).
  4. `scripts/plan_stats.py`: pure-stdlib exact Simpson noncentral-t quadrature for paired/two-sample power, minimum detectable effect, required sample size, cost-power tables, and unit conversions.
  5. `scripts/exp_dates.py`: working/calendar-day milestone chain calculations.
  6. `scripts/exp_finalize.py`: merges answer sections into `/app/output/result.json` with `case_id` and every `output_contract` field, checks source resolution, verbatim quotes (CJK/punctuation-tolerant + `"silent"`), stated totals vs ledger, auxiliary-key collision safety, failure-chain check status, and non-blocking six-dimension rigor audit; writes `report.md` (plus `report.html` if `pandoc` is available).
- **Templates & example**: `templates/model.template.json`, `templates/answer.template.json`, and `examples/minimal/` (invented placeholder example only).
- **Scope & limits**: Planning prices and booking windows are planning inputs, not vendor quotes or real approvals. Missing prices, safety/ethics reviews, and unverified facts are explicitly recorded in `missing_information`, `uncertainty`, and `confirmations`.

## 好效果 (Verification performed)

- Built directly on our prior high-performing `experiment-plan-generator` 1.0.0 architecture, adding only targeted deterministic upgrades (exact noncentral-t power, minimum-makespan exclusive/multi-unit scheduling with critical-path recovery, failure-chain retry-vs-deadline analysis, bill-of-materials parity, missing-price lower-bound headroom checks, multi-version `plan_diff` / Pareto tradeoff, auxiliary-key guard, and CJK-tolerant quote normalization).
- Deterministic unit checks (`PYTHONDONTWRITEBYTECODE=1`) verify script syntax, `plan_stats.py` accuracy against `scipy.stats.nct`, `plan_calc.py` failure-chain/retry/booking/parity/lower-bound/diff logic, `exp_finalize.py` schema assembly, and pure UTF-8 text bundle hygiene.
- No formal test answers, secrets, binary files, or fabricated benchmark scores are included.
