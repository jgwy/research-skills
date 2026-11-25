# Method: draft first, verify and render afterwards

## Why
- The plan-as-data mode (versions 1.x: the model fills JSON parts, scripts render the proposal) fixed structure but
  cost reading accuracy, and its long JSON writes can truncate at the response cap.
- Version 3 lets the model write the proposal as it would without the skill. The scripts keep what made the skill
  reliable (indexing, an audit of likely misreadings, an early result.json, checks, rendering) and add what a free
  draft tends to miss.

## How
1. `prep.py` makes the inputs citable and writes the audit page:
   - flattens the case, every material file and any guide/work-order JSON into units with ids;
   - extracts the brief's period, budget, people, length and counts (case.json and guide files; empty keys and
     absent values become BRIEF GAP lines);
   - writes the digest pages and an early result.json with every output_contract key;
   - writes `audit.md`: the brief's envelope and the demands that cannot fit it; impossible or inconsistent
     statistics (values outside their valid range, numbers that disagree between places); where abstract numbers recur; comparative
     claims; possibly garbled tables; the domain label against the title; the limits, confounds and open
     questions the source states.
2. The model writes `draft.md` freely and cites unit ids in brackets.
3. `finish.py` checks the draft (codes in check_report.md):
   - C1 citations resolve; N1/N2 source numbers in reporting sentences sit in the cited unit; Q1 English quotations
     are verbatim; L1 planned-vs-done wording; L2 superlatives; T2 no workflow names; T3 dates not in the material;
   - S1 the seven elements; A1 question-objective-route-milestone table; R1-R3 risk table (trigger, fallback,
     decision time, data/method/schedule/ethics); F1 every brief gap asked in the confirmation list; F2 budget table
     with a total when a budget is given; F3 a confirmation list; F4 no money amounts when the brief gives no budget;
   - L3 body length; P1 months within the period; B1 budget total within the cap.

   It then renders md/docx/Gantt/evidence map/result.json and a background PDF preview (render.py).
4. On the first clean check, `review_sheet.md` puts each numeric, comparative or universal claim next to the window
   of the paragraph it cites; the model reads it once and fixes real misreadings (skipped when time is short).

## Limits
The checks verify citations, numbers, structure and the brief's envelope. They cannot judge the research idea or
prove that a paraphrase is faithful; the review sheet helps the model look, it does not decide.

## Maintenance
Stdlib Python 3.8+. Optional: matplotlib (Gantt PNG), LibreOffice or pandoc+xelatex (PDF), pdftoppm (PNG preview),
pdftotext (PDF input). Report problems with the case.json, draft.md and check_report.md attached (see CHANGELOG.md).
