# work/findings.json schema (read by scripts/rd_ledger.py)

One JSON object. Every field is optional unless marked required. Keep it short: one finding per comparison that the
section will report, including every non-significant one.

```json
{
 "design": "randomised controlled experiment | observational cohort | cross-sectional | in vitro ...",
 "alpha": 0.05,
 "findings": [
  {
   "id": "R1",                              // required, R1..Rn; used as [[R1]] anchors
   "statement": "Treated vs control: outcome higher",  // required, one line, neutral
   "figure": "Fig 2B",                      // figure/table label as in the captions (or "图1", "Table 3")
   "source": "stat_output.txt blk2",        // locator (fact loc or paragraph id such as X01-P032)
   "groups": ["treated", "control"],         // or "comparison": "correlation" / "trend over time"
   "test": "Welch t",                       // as the source names it; "test not stated" if missing
   "p": "0.004",                            // "0.27", "<0.05", "ns", or omit when no test
   "ci": [1.1, 4.3],                        // optional; used when p is missing (null value: ci_null, default 0)
   "errbar": "SD",                          // SD | SEM | 95% CI | IQR | range | UNDEFINED (caption silent)
   "design": "observational correlation",   // optional per-finding override (correlations are observational)
   "from_figure_only": false,               // true when the value is only readable from a figure image
   "priority": "primary",                   // primary (default) | secondary (not required in the text)
   "values": [                              // numbers the text will use, each linked to the fact base
     "2.7",                                 // plain string: rd_ledger.py links it to the fact base
     {"text": "1.4 times", "derived": "10.4/7.7", "loc": "computed from the two group means"}
   ]
  }
 ],
 "discussion_points": [
  {"id": "D1", "type": "comparison-consistent | comparison-inconsistent | mechanism-speculative | implication",
   "basis": ["R2", "R4"],                   // finding ids this point rests on (required unless literature given)
   "literature": ["1"],                     // reference numbers from the digest only
   "claim": "agrees with the direction reported in [1]"}
 ],
 "limitations": [
  {"id": "L1", "category": "sample | measurement | design | statistics | generalizability",
   "text": "one instrument, calibrated once; drift over the season not assessed"}
 ],
 "human_confirmation": ["axis unit of Fig 2 not given", "sample size stated only in the abstract"]
}
```

The comments above are for reading only; the real file must be plain JSON without comments.
A worked file: `examples/minimal/work/findings.json`. rd_init.py writes `work/findings_draft.json` (candidate findings with
`_auto` keys) to start from. Write values as plain strings; rd_ledger.py links them to facts (do not look up fids).

Tier rules applied by rd_ledger.py:

| tier | condition | write | never write |
|---|---|---|---|
| SIG-EXP | p < alpha or CI excludes null; experimental design | "X increased Y (test, P = ...)" | proves, 证实 |
| SIG-OBS | significant; observational / correlation / unknown design | "was associated with", "correlated with (r = ...)" | caused, led to, 导致 |
| NS | test reported, not significant | "did not differ significantly (P = ...)" | increased, no effect, 无影响 |
| NO-TEST | groups compared, no test in the materials | "numerically higher; no test was reported" | significant, 显著 |
| FIG-ONLY | value only visible in a figure image | "approximately ... (read from Fig N; to be confirmed)" | exact values |
| DESCR | single-group value | "12.4 +- 1.2 (mean +- SD, n = 23)" | significant |
