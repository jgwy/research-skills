EXAMPLE OUTPUT (illustrative only, not a real case result)

Baseline coverage S1: 1/3 eligible references = 0.33 (executed searches only)
- K01 MISS S1 vocabulary_gap: 'photovoltaic' absent (the citation writes 'PV'); evaluated on the unstructured citation string, lower confidence
- K02 MISS S1 time_window: year 2015 fails query clause PUB_YEAR:[2016 TO 2030]; ALSO vocabulary_gap: 'soiling' and 'photovoltaic' absent from the title
S2 (designed query, basis vocabulary_gap): DESIGNED, NOT EXECUTED - recommended for a live run; it does not change coverage.
Residual misses: K01 (vocabulary: abbreviation PV), K02 (time window + vocabulary).
