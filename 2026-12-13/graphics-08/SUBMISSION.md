# Good task

A repeated instrument reading is not an independent specimen. When local sample IDs restart in different batches, collapsing them silently changes the group counts, apparent completeness and error bars. The worksheet and sampling design must specify the units, eligibility rules, pair relationships and target uncertainty statistic.

# Good work

Run `python3 make_plot.py RAW.csv DESIGN.json OUTPUT_DIR`. The helper interprets explicit grouping, eligibility and display settings. The plotter preserves composite identifiers as string tuples, filters raw records, aggregates technical repeats on the specified scale, selects complete pairs and gives each retained independent unit equal weight. It exports a native SVG, a 600 dpi PNG, an English caption and a machine-readable record of group centers, limits and excluded units.

# Observed effect and limits

On a paired archive with unequal repeat counts, missing and invalid measurements and local identifiers reused across batches, the previous entry did not resolve the independent key. The revised entry rendered both files and exposed the retained counts, transformed endpoints and distinct exclusion reasons. In a separate three-condition linear example, the previous entry merged unrelated same-numbered specimens; the revised entry recovered the hand-calculated centers and excluded the incomplete specimen. Neither example establishes a universal treatment effect. Machine parsing supports explicit rules and recognized descriptions; interpret nonstandard statistical conventions against the stated design before plotting.
